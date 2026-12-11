import hashlib
import json
from datetime import datetime, timezone
from typing import Any
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import (
    AgentJob,
    AgentMemory,
    Approval,
    Artifact,
    AuditLog,
    EligibilityResult,
    RecruitmentDrive,
    ToolExecution,
)


def create_approval_request_for_job(
    session: Session,
    drive_id: int,
    job_id: int,
    proposed_actions: list[dict[str, Any]] | None = None,
    approval_kind: str = "EXTERNAL_ACTIONS",
    step_id: str | None = None,
) -> dict[str, Any]:
    existing_rows = session.scalars(
        select(Approval).where(
            Approval.agent_job_id == job_id,
            Approval.status.in_(["PENDING_APPROVAL", "APPROVED"]),
        )
    ).all()
    for row in existing_rows:
        acts = row.proposed_actions or []
        is_req_review = any(a.get("type") == "REQUIREMENTS_REVIEW" for a in acts)
        if approval_kind == "REQUIREMENTS_REVIEW" and is_req_review:
            return {"approval_id": row.id, "status": row.status, "reused": True}
        if approval_kind == "EXTERNAL_ACTIONS" and not is_req_review:
            row_step = acts[0].get("step_id") if acts else None
            if step_id is None or row_step == step_id:
                return {"approval_id": row.id, "status": row.status, "reused": True}

    actions = proposed_actions or [
        {"tool_name": "export_recruitment_sheet", "description": "Generate 4-sheet Excel eligibility report", "step_id": step_id},
        {"tool_name": "create_calendar_event", "description": "Generate importable .ics calendar event", "step_id": step_id},
        {"tool_name": "send_test_email", "description": "Send test notification to authorized demo recipient", "step_id": step_id},
    ]
    canonical = json.dumps(actions, sort_keys=True)
    payload_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    approval = Approval(
        agent_job_id=job_id,
        proposed_actions=actions,
        action_payload_hash=payload_hash,
        status="PENDING_APPROVAL",
    )
    session.add(approval)
    session.flush()
    return {
        "approval_id": approval.id,
        "status": approval.status,
        "action_payload_hash": payload_hash,
        "reused": False,
    }


def recover_legacy_pending_approvals(session: Session) -> list[int]:
    """Recover jobs stuck in PENDING_APPROVAL without a pending Approval record."""
    recovered_ids: list[int] = []
    stuck_jobs = session.scalars(
        select(AgentJob).where(AgentJob.status == "PENDING_APPROVAL")
    ).all()

    for job in stuck_jobs:
        has_pending = session.scalar(
            select(Approval).where(
                Approval.agent_job_id == job.id,
                Approval.status == "PENDING_APPROVAL",
            )
        )
        if has_pending:
            continue

        drive = session.get(RecruitmentDrive, job.recruitment_drive_id)
        reqs = (drive.extracted_requirements or {}) if drive else {}
        if reqs.get("needs_coordinator_review"):
            # Supersede any legacy APPROVED external-action record created at step 0
            legacy_approved = session.scalars(
                select(Approval).where(
                    Approval.agent_job_id == job.id,
                    Approval.status == "APPROVED",
                )
            ).all()
            for old in legacy_approved:
                acts = old.proposed_actions or []
                if not any(a.get("type") == "REQUIREMENTS_REVIEW" for a in acts):
                    old.status = "SUPERSEDED"
                    old.reason = "Superseded by separated REQUIREMENTS_REVIEW gate."

            res = create_approval_request_for_job(
                session,
                job.recruitment_drive_id,
                job.id,
                proposed_actions=[
                    {
                        "type": "REQUIREMENTS_REVIEW",
                        "tool_name": "requirements_review",
                        "description": "Confirm or clarify missing/ambiguous recruitment criteria before eligibility evaluation.",
                        "missing_or_ambiguous_fields": reqs.get("missing_or_ambiguous_fields", []),
                    }
                ],
                approval_kind="REQUIREMENTS_REVIEW",
            )
            session.add(
                AuditLog(
                    agent_job_id=job.id,
                    event_type="APPROVAL_RECOVERED",
                    action="recover_legacy_pending_approvals",
                    decision_summary=f"Restored pending REQUIREMENTS_REVIEW approval #{res['approval_id']}.",
                    status="SUCCESS",
                )
            )
            recovered_ids.append(res["approval_id"])
        elif job.current_step > 0:
            step_key = f"step_{job.current_step}"
            res = create_approval_request_for_job(
                session,
                job.recruitment_drive_id,
                job.id,
                approval_kind="EXTERNAL_ACTIONS",
                step_id=step_key,
            )
            session.add(
                AuditLog(
                    agent_job_id=job.id,
                    event_type="APPROVAL_RECOVERED",
                    action="recover_sequential_approval",
                    decision_summary=f"Restored pending EXTERNAL_ACTIONS approval #{res['approval_id']} for {step_key}.",
                    status="SUCCESS",
                )
            )
            recovered_ids.append(res["approval_id"])

    session.flush()
    return recovered_ids


def generate_execution_report_for_job(
    session: Session,
    drive_id: int,
    job_id: int,
) -> dict[str, Any]:
    drive = session.get(RecruitmentDrive, drive_id)
    job = session.get(AgentJob, job_id)
    if not drive or not job:
        raise ValueError("Drive or Job not found for execution report.")

    elig_rows = session.scalars(
        select(EligibilityResult).where(EligibilityResult.recruitment_drive_id == drive_id)
    ).all()
    total_eval = len(elig_rows)
    eligible_count = sum(1 for r in elig_rows if r.eligibility_status == "ELIGIBLE")
    ineligible_count = sum(1 for r in elig_rows if r.eligibility_status == "INELIGIBLE")
    needs_review_count = sum(1 for r in elig_rows if r.eligibility_status == "NEEDS_REVIEW")

    execs = session.scalars(
        select(ToolExecution).where(ToolExecution.agent_job_id == job_id).order_by(ToolExecution.id.asc())
    ).all()
    approvals = session.scalars(
        select(Approval).where(Approval.agent_job_id == job_id).order_by(Approval.id.desc())
    ).all()
    artifacts = session.scalars(
        select(Artifact).where(Artifact.agent_job_id == job_id).order_by(Artifact.id.asc())
    ).all()
    logs = session.scalars(
        select(AuditLog).where(AuditLog.agent_job_id == job_id).order_by(AuditLog.id.asc())
    ).all()

    duration_seconds = None
    if job.started_at:
        end_ts = job.completed_at or datetime.now(timezone.utc)
        started = job.started_at if job.started_at.tzinfo else job.started_at.replace(tzinfo=timezone.utc)
        ended = end_ts if end_ts.tzinfo else end_ts.replace(tzinfo=timezone.utc)
        duration_seconds = round((ended - started).total_seconds(), 3)

    report = {
        "drive": {
            "id": drive.id,
            "company_name": drive.company_name,
            "job_role": drive.job_role,
            "status": drive.status,
        },
        "job": {
            "id": job.id,
            "status": job.status,
            "execution_duration_seconds": duration_seconds,
        },
        "eligibility_statistics": {
            "total_evaluated": total_eval,
            "eligible_count": eligible_count,
            "ineligible_count": ineligible_count,
            "needs_review_count": needs_review_count,
        },
        "approval_status": approvals[0].status if approvals else "NONE",
        "tool_executions": [
            {
                "tool_name": e.tool_name,
                "status": e.status,
                "error_details": e.error_details,
                "completed_at": e.completed_at.isoformat() if e.completed_at else None,
            }
            for e in execs
        ],
        "artifacts": [
            {
                "id": a.id,
                "artifact_type": a.artifact_type,
                "filename": a.filename,
                "size_bytes": a.size_bytes,
            }
            for a in artifacts
        ],
        "estimated_manual_workload": {
            "estimated_minutes": 45,
            "label": "ESTIMATE",
            "assumptions": "Estimated 1 min/student for manual eligibility screening + 13 mins for sheet/calendar/email drafting.",
        },
        "audit_history_count": len(logs),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }

    mem = session.scalar(
        select(AgentMemory).where(
            AgentMemory.recruitment_drive_id == drive_id,
            AgentMemory.scope == "reporting",
            AgentMemory.memory_key == "execution_report",
        )
    )
    if mem is None:
        session.add(
            AgentMemory(
                recruitment_drive_id=drive_id,
                scope="reporting",
                memory_key="execution_report",
                structured_value=report,
            )
        )
    else:
        mem.structured_value = report
    session.flush()
    return report
