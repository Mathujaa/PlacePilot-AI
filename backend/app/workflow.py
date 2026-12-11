from datetime import datetime, timezone
from enum import Enum


class JobStatus(str, Enum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


ALLOWED_TRANSITIONS: dict[JobStatus, set[JobStatus]] = {
    JobStatus.QUEUED: {JobStatus.RUNNING, JobStatus.CANCELLED, JobStatus.FAILED},
    JobStatus.RUNNING: {
        JobStatus.PENDING_APPROVAL,
        JobStatus.COMPLETED,
        JobStatus.FAILED,
        JobStatus.CANCELLED,
    },
    JobStatus.PENDING_APPROVAL: {
        JobStatus.APPROVED,
        JobStatus.REJECTED,
        JobStatus.CANCELLED,
    },
    JobStatus.APPROVED: {JobStatus.RUNNING, JobStatus.FAILED, JobStatus.CANCELLED},
    JobStatus.REJECTED: set(),
    JobStatus.COMPLETED: set(),
    JobStatus.FAILED: {JobStatus.QUEUED},
    JobStatus.CANCELLED: set(),
}


class InvalidStateTransitionError(ValueError):
    """Raised when an AgentJob state transition is not permitted."""


def transition_job_state(job, target_status: JobStatus | str, error_message: str | None = None) -> None:
    current = JobStatus(job.status)
    target = JobStatus(target_status)

    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidStateTransitionError(
            f"Invalid transition from {current.value} to {target.value}"
        )

    now = datetime.now(timezone.utc)
    job.status = target.value

    if target == JobStatus.RUNNING and job.started_at is None:
        job.started_at = now
    if target in {JobStatus.COMPLETED, JobStatus.REJECTED, JobStatus.CANCELLED}:
        job.completed_at = now
    if target == JobStatus.FAILED:
        job.error_message = error_message
    elif target == JobStatus.QUEUED:
        job.error_message = None
