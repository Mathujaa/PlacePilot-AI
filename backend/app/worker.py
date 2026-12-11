import os
import socket
import time
from datetime import datetime, timedelta, timezone
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from app.agent import AgentExecutionError, PlacePilotAgent
from app.ai_provider import AIProvider, AIProviderError, AITimeoutError, GeminiAIProvider
from app.db import create_db_engine, create_session_factory, init_db, session_scope
from app.models import AgentJob, AgentMemory, AuditLog, RecruitmentDrive
from app.workflow import JobStatus, transition_job_state


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def record_worker_heartbeat(session: Session, worker_id: str) -> None:
    now = _utcnow()
    mem = session.scalar(
        select(AgentMemory).where(
            AgentMemory.recruitment_drive_id.is_(None),
            AgentMemory.scope == "worker",
            AgentMemory.memory_key == worker_id,
        )
    )
    payload = {
        "worker_id": worker_id,
        "last_heartbeat": now.isoformat(),
        "status": "ONLINE",
    }
    if mem is None:
        session.add(
            AgentMemory(
                recruitment_drive_id=None,
                scope="worker",
                memory_key=worker_id,
                structured_value=payload,
            )
        )
    else:
        mem.structured_value = payload
    session.flush()


def claim_next_job(
    session: Session,
    worker_id: str,
    lease_seconds: int = 60,
) -> tuple[int, bool] | None:
    """Atomically claim the next eligible job. Returns (job_id, is_recovery) or None."""
    now = _utcnow()
    lease_until = now + timedelta(seconds=lease_seconds)

    candidates = session.scalars(
        select(AgentJob)
        .where(
            (
                (AgentJob.status == JobStatus.QUEUED.value)
                & ((AgentJob.next_retry_at.is_(None)) | (AgentJob.next_retry_at <= now))
            )
            | (AgentJob.status == JobStatus.APPROVED.value)
            | (
                (AgentJob.status == JobStatus.RUNNING.value)
                & (AgentJob.lease_expires_at.is_not(None))
                & (AgentJob.lease_expires_at < now)
            )
        )
        .order_by(AgentJob.id.asc())
    ).all()

    for cand in candidates:
        is_recovery = cand.status == JobStatus.RUNNING.value
        stmt = (
            update(AgentJob)
            .where(
                AgentJob.id == cand.id,
                AgentJob.status == cand.status,
            )
            .values(
                worker_id=worker_id,
                claimed_at=now,
                last_heartbeat=now,
                lease_expires_at=lease_until,
                status=JobStatus.RUNNING.value,
                started_at=cand.started_at or now,
            )
        )
        res = session.execute(stmt)
        if res.rowcount == 1:
            session.add(
                AuditLog(
                    agent_job_id=cand.id,
                    event_type="WORKER_RECOVERY" if is_recovery else "JOB_CLAIMED",
                    action="claim_job",
                    decision_summary=(
                        f"Worker {worker_id} recovered expired lease at step {cand.current_step}."
                        if is_recovery
                        else f"Worker {worker_id} claimed job."
                    ),
                    status="SUCCESS",
                    sanitized_metadata={"worker_id": worker_id, "is_recovery": is_recovery},
                )
            )
            session.flush()
            return cand.id, is_recovery

    return None


def _is_transient_error(exc: Exception) -> bool:
    if isinstance(exc, (AITimeoutError, TimeoutError, ConnectionError, OperationalError)):
        return True
    cause = exc.__cause__
    if cause and isinstance(cause, (AITimeoutError, TimeoutError, ConnectionError, OperationalError)):
        return True
    return False


def process_one_job(
    session_factory,
    ai_provider: AIProvider,
    worker_id: str,
    lease_seconds: int = 60,
) -> bool:
    with session_scope(session_factory) as session:
        record_worker_heartbeat(session, worker_id)
        claimed = claim_next_job(session, worker_id, lease_seconds=lease_seconds)
        if claimed is None:
            return False
        job_id, _is_recovery = claimed

    with session_scope(session_factory) as session:
        job = session.get(AgentJob, job_id)
        if not job:
            return False
        drive = session.get(RecruitmentDrive, job.recruitment_drive_id)
        agent = PlacePilotAgent(ai_provider=ai_provider)

        try:
            agent.analyze_and_plan(session, drive, job)
            job.last_completed_step = job.current_step
            job.last_heartbeat = _utcnow()
            job.lease_expires_at = None
        except Exception as exc:
            if _is_transient_error(exc) and job.attempt_count < job.max_retries:
                job.attempt_count += 1
                backoff_sec = 2 ** job.attempt_count
                job.next_retry_at = _utcnow() + timedelta(seconds=backoff_sec)
                job.status = JobStatus.QUEUED.value
                job.error_message = str(exc)
                job.lease_expires_at = None
                if drive:
                    drive.status = JobStatus.QUEUED.value
                session.add(
                    AuditLog(
                        agent_job_id=job.id,
                        event_type="RETRY_SCHEDULED",
                        action="schedule_retry",
                        decision_summary=f"Transient error; retry {job.attempt_count}/{job.max_retries} in {backoff_sec}s.",
                        status="WARNING",
                        sanitized_metadata={"attempt": job.attempt_count, "backoff_seconds": backoff_sec},
                    )
                )
            else:
                if job.status != JobStatus.FAILED.value:
                    transition_job_state(job, JobStatus.FAILED, str(exc))
                if drive:
                    drive.status = JobStatus.FAILED.value
                job.lease_expires_at = None
                session.add(
                    AuditLog(
                        agent_job_id=job.id,
                        event_type="JOB_FAILED",
                        action="fail_job",
                        decision_summary=f"Job failed permanently: {exc}",
                        status="FAILED",
                    )
                )

    return True


def run_worker_loop(
    database_url: str | None = None,
    ai_provider: AIProvider | None = None,
    poll_interval: float | None = None,
    lease_seconds: int | None = None,
    max_iterations: int | None = None,
) -> None:
    engine = create_db_engine(database_url)
    init_db(engine)
    session_factory = create_session_factory(engine)

    provider = ai_provider or GeminiAIProvider()
    worker_id = f"worker-{socket.gethostname()}-{os.getpid()}"
    interval = poll_interval if poll_interval is not None else float(
        os.getenv("WORKER_POLL_INTERVAL_SECONDS", "2")
    )
    lease = lease_seconds if lease_seconds is not None else int(
        os.getenv("WORKER_LEASE_SECONDS", "60")
    )

    iterations = 0
    while max_iterations is None or iterations < max_iterations:
        iterations += 1
        worked = process_one_job(session_factory, provider, worker_id, lease_seconds=lease)
        if not worked and (max_iterations is None or iterations < max_iterations):
            time.sleep(interval)
