from dataclasses import dataclass
from typing import Any, Callable
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.ai_schemas import RecruitmentRequirements
from app.eligibility import evaluate_drive_eligibility
from app.executors import (
    create_calendar_event_for_drive,
    export_recruitment_sheet_for_drive,
    send_test_email_for_drive,
)
from app.models import AgentJob, AgentMemory, RecruitmentDrive, Student
from app.preparers import prepare_calendar_event_for_drive, prepare_notifications_for_drive
from app.reporting import create_approval_request_for_job, generate_execution_report_for_job


class ToolUnavailableError(RuntimeError):
    """Raised when a registered tool is not yet implemented/available."""


class GetStudentsInput(BaseModel):
    departments: list[str] = Field(default_factory=list)
    graduation_years: list[int] = Field(default_factory=list)


class GetStudentsOutput(BaseModel):
    total_matching: int
    student_ids: list[int]


class ReadMemoryInput(BaseModel):
    scope: str = Field(min_length=1, max_length=64)
    memory_key: str = Field(min_length=1, max_length=128)


class ReadMemoryOutput(BaseModel):
    found: bool
    structured_value: Any = None


class WriteMemoryInput(BaseModel):
    scope: str = Field(min_length=1, max_length=64)
    memory_key: str = Field(min_length=1, max_length=128)
    structured_value: Any = None


class WriteMemoryOutput(BaseModel):
    saved: bool
    scope: str
    memory_key: str


class GenericToolPayload(BaseModel):
    model_config = {"extra": "allow"}


@dataclass
class ToolContract:
    name: str
    description: str
    input_schema: type[BaseModel]
    output_schema: type[BaseModel]
    permission: str
    side_effect: str
    requires_approval: bool
    available: bool
    handler: Callable[[Session, int, dict[str, Any]], dict[str, Any]] | None = None


def _handle_get_students(session: Session, _drive_id: int, args: dict[str, Any]) -> dict[str, Any]:
    validated = GetStudentsInput(**args)
    stmt = select(Student)
    if validated.departments:
        stmt = stmt.where(Student.department.in_(validated.departments))
    if validated.graduation_years:
        stmt = stmt.where(Student.graduation_year.in_(validated.graduation_years))
    students = session.scalars(stmt).all()
    # Data minimization: return internal IDs and count only, no names/emails.
    out = GetStudentsOutput(
        total_matching=len(students),
        student_ids=[s.id for s in students],
    )
    return out.model_dump()


def _handle_read_memory(session: Session, drive_id: int, args: dict[str, Any]) -> dict[str, Any]:
    validated = ReadMemoryInput(**args)
    mem = session.scalar(
        select(AgentMemory).where(
            AgentMemory.recruitment_drive_id == drive_id,
            AgentMemory.scope == validated.scope,
            AgentMemory.memory_key == validated.memory_key,
        )
    )
    out = ReadMemoryOutput(
        found=mem is not None,
        structured_value=mem.structured_value if mem else None,
    )
    return out.model_dump()


def _handle_write_memory(session: Session, drive_id: int, args: dict[str, Any]) -> dict[str, Any]:
    validated = WriteMemoryInput(**args)
    mem = session.scalar(
        select(AgentMemory).where(
            AgentMemory.recruitment_drive_id == drive_id,
            AgentMemory.scope == validated.scope,
            AgentMemory.memory_key == validated.memory_key,
        )
    )
    if mem is None:
        mem = AgentMemory(
            recruitment_drive_id=drive_id,
            scope=validated.scope,
            memory_key=validated.memory_key,
            structured_value=validated.structured_value,
        )
        session.add(mem)
    else:
        mem.structured_value = validated.structured_value
    session.flush()
    out = WriteMemoryOutput(
        saved=True,
        scope=validated.scope,
        memory_key=validated.memory_key,
    )
    return out.model_dump()


def _handle_evaluate_eligibility(session: Session, drive_id: int, _args: dict[str, Any]) -> dict[str, Any]:
    drive = session.get(RecruitmentDrive, drive_id)
    if not drive or not drive.extracted_requirements:
        raise ValueError("Extracted requirements not found for drive.")
    reqs = RecruitmentRequirements(**drive.extracted_requirements)
    summary = evaluate_drive_eligibility(session, drive_id, reqs)
    return {
        "total_evaluated": summary["total_evaluated"],
        "eligible_count": summary["eligible_count"],
        "ineligible_count": summary["ineligible_count"],
        "needs_review_count": summary["needs_review_count"],
        "eligibility_percentage": summary["eligibility_percentage"],
    }


def _handle_prepare_notifications(session: Session, drive_id: int, _args: dict[str, Any]) -> dict[str, Any]:
    payload = prepare_notifications_for_drive(session, drive_id)
    return {
        "drive_id": payload["drive_id"],
        "total_drafts": payload["total_drafts"],
    }


def _handle_prepare_calendar_event(session: Session, drive_id: int, _args: dict[str, Any]) -> dict[str, Any]:
    preview = prepare_calendar_event_for_drive(session, drive_id)
    return {
        "drive_id": preview["drive_id"],
        "prepared": preview["prepared"],
        "event_type": preview["event_type"],
    }


def _get_latest_job_id(session: Session, drive_id: int) -> int:
    job = session.scalar(
        select(AgentJob).where(AgentJob.recruitment_drive_id == drive_id).order_by(AgentJob.id.desc())
    )
    if not job:
        raise ValueError(f"No AgentJob found for drive {drive_id}")
    return job.id


def _handle_request_approval(session: Session, drive_id: int, args: dict[str, Any]) -> dict[str, Any]:
    job_id = _get_latest_job_id(session, drive_id)
    return create_approval_request_for_job(
        session, drive_id, job_id, step_id=args.get("_step_id")
    )


def _handle_export_sheet(session: Session, drive_id: int, _args: dict[str, Any]) -> dict[str, Any]:
    job_id = _get_latest_job_id(session, drive_id)
    return export_recruitment_sheet_for_drive(session, drive_id, job_id)


def _handle_create_calendar(session: Session, drive_id: int, _args: dict[str, Any]) -> dict[str, Any]:
    job_id = _get_latest_job_id(session, drive_id)
    return create_calendar_event_for_drive(session, drive_id, job_id)


def _handle_send_test_email(session: Session, drive_id: int, _args: dict[str, Any]) -> dict[str, Any]:
    job_id = _get_latest_job_id(session, drive_id)
    return send_test_email_for_drive(session, drive_id, job_id)


def _handle_generate_report(session: Session, drive_id: int, _args: dict[str, Any]) -> dict[str, Any]:
    job_id = _get_latest_job_id(session, drive_id)
    return generate_execution_report_for_job(session, drive_id, job_id)


def build_tool_registry() -> dict[str, ToolContract]:
    contracts = [
        ToolContract(
            name="get_students",
            description="Retrieve matching synthetic student IDs without PII.",
            input_schema=GetStudentsInput,
            output_schema=GetStudentsOutput,
            permission="READ_STUDENTS",
            side_effect="READ_ONLY",
            requires_approval=False,
            available=True,
            handler=_handle_get_students,
        ),
        ToolContract(
            name="read_agent_memory",
            description="Read persistent scoped memory for the recruitment drive.",
            input_schema=ReadMemoryInput,
            output_schema=ReadMemoryOutput,
            permission="READ_MEMORY",
            side_effect="READ_ONLY",
            requires_approval=False,
            available=True,
            handler=_handle_read_memory,
        ),
        ToolContract(
            name="write_agent_memory",
            description="Write persistent scoped memory for the recruitment drive.",
            input_schema=WriteMemoryInput,
            output_schema=WriteMemoryOutput,
            permission="WRITE_MEMORY",
            side_effect="INTERNAL_STATE",
            requires_approval=False,
            available=True,
            handler=_handle_write_memory,
        ),
        ToolContract(
            name="evaluate_eligibility",
            description="Evaluate student eligibility against extracted criteria.",
            input_schema=GenericToolPayload,
            output_schema=GenericToolPayload,
            permission="EVALUATE_ELIGIBILITY",
            side_effect="INTERNAL_STATE",
            requires_approval=False,
            available=True,
            handler=_handle_evaluate_eligibility,
        ),
        ToolContract(
            name="prepare_notifications",
            description="Prepare personalized notification drafts for eligible students.",
            input_schema=GenericToolPayload,
            output_schema=GenericToolPayload,
            permission="PREPARE_NOTIFICATIONS",
            side_effect="INTERNAL_STATE",
            requires_approval=False,
            available=True,
            handler=_handle_prepare_notifications,
        ),
        ToolContract(
            name="prepare_calendar_event",
            description="Prepare recruitment event details and schedule payload.",
            input_schema=GenericToolPayload,
            output_schema=GenericToolPayload,
            permission="PREPARE_CALENDAR",
            side_effect="INTERNAL_STATE",
            requires_approval=False,
            available=True,
            handler=_handle_prepare_calendar_event,
        ),
        ToolContract(
            name="export_recruitment_sheet",
            description="Export or update recruitment spreadsheet.",
            input_schema=GenericToolPayload,
            output_schema=GenericToolPayload,
            permission="EXPORT_SHEET",
            side_effect="EXTERNAL_FILE",
            requires_approval=True,
            available=True,
            handler=_handle_export_sheet,
        ),
        ToolContract(
            name="send_test_email",
            description="Send test email notification to approved recipients.",
            input_schema=GenericToolPayload,
            output_schema=GenericToolPayload,
            permission="SEND_EMAIL",
            side_effect="EXTERNAL_NOTIFICATION",
            requires_approval=True,
            available=True,
            handler=_handle_send_test_email,
        ),
        ToolContract(
            name="create_calendar_event",
            description="Create calendar event for recruitment drive.",
            input_schema=GenericToolPayload,
            output_schema=GenericToolPayload,
            permission="CREATE_CALENDAR",
            side_effect="EXTERNAL_CALENDAR",
            requires_approval=True,
            available=True,
            handler=_handle_create_calendar,
        ),
        ToolContract(
            name="request_approval",
            description="Request coordinator approval before external actions.",
            input_schema=GenericToolPayload,
            output_schema=GenericToolPayload,
            permission="REQUEST_APPROVAL",
            side_effect="APPROVAL_GATE",
            requires_approval=False,
            available=True,
            handler=_handle_request_approval,
        ),
        ToolContract(
            name="generate_execution_report",
            description="Generate final workflow execution report.",
            input_schema=GenericToolPayload,
            output_schema=GenericToolPayload,
            permission="GENERATE_REPORT",
            side_effect="READ_ONLY",
            requires_approval=False,
            available=True,
            handler=_handle_generate_report,
        ),
    ]
    return {c.name: c for c in contracts}
