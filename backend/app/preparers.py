from typing import Any
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.ai_schemas import RecruitmentRequirements
from app.models import AgentMemory, EligibilityResult, RecruitmentDrive, Student


def _upsert_memory(
    session: Session,
    drive_id: int,
    scope: str,
    memory_key: str,
    value: Any,
) -> None:
    mem = session.scalar(
        select(AgentMemory).where(
            AgentMemory.recruitment_drive_id == drive_id,
            AgentMemory.scope == scope,
            AgentMemory.memory_key == memory_key,
        )
    )
    if mem is None:
        session.add(
            AgentMemory(
                recruitment_drive_id=drive_id,
                scope=scope,
                memory_key=memory_key,
                structured_value=value,
            )
        )
    else:
        mem.structured_value = value
    session.flush()


def prepare_notifications_for_drive(
    session: Session,
    drive_id: int,
) -> dict[str, Any]:
    drive = session.get(RecruitmentDrive, drive_id)
    if not drive:
        raise ValueError(f"Recruitment drive {drive_id} not found.")

    reqs = RecruitmentRequirements(**(drive.extracted_requirements or {}))
    rows = session.execute(
        select(EligibilityResult, Student)
        .join(Student, EligibilityResult.student_id == Student.id)
        .where(
            EligibilityResult.recruitment_drive_id == drive_id,
            EligibilityResult.eligibility_status == "ELIGIBLE",
        )
        .order_by(Student.registration_number.asc())
    ).all()

    company = reqs.company_name or drive.company_name or "Unspecified Company"
    role = reqs.job_role or drive.job_role or "Unspecified Role"
    deadline = reqs.application_deadline or drive.application_deadline or "Not specified"
    rec_dt = reqs.recruitment_datetime or "Not specified"
    instructions = reqs.application_instructions or "Follow placement cell instructions."

    drafts: list[dict[str, Any]] = []
    seen_students: set[int] = set()

    for _er, student in rows:
        if student.id in seen_students:
            continue
        seen_students.add(student.id)
        subject = f"[PlacePilot] Campus Recruitment Opportunity: {company} — {role}"
        body = (
            f"Dear {student.name} ({student.registration_number}),\n\n"
            f"You are preliminarily eligible for the following campus recruitment drive:\n"
            f"- Company: {company}\n"
            f"- Role: {role}\n"
            f"- Recruitment Date/Time: {rec_dt}\n"
            f"- Application Deadline: {deadline}\n"
            f"- Instructions: {instructions}\n\n"
            f"Regards,\nCampus Placement Cell"
        )
        drafts.append({
            "student_id": student.id,
            "registration_number": student.registration_number,
            "recipient_email": student.synthetic_email,
            "subject": subject,
            "body": body,
            "status": "DRAFT",
        })

    payload = {
        "drive_id": drive_id,
        "total_drafts": len(drafts),
        "drafts": drafts,
    }
    _upsert_memory(session, drive_id, "preparation", "notifications_draft", payload)
    return payload


def prepare_calendar_event_for_drive(
    session: Session,
    drive_id: int,
) -> dict[str, Any]:
    drive = session.get(RecruitmentDrive, drive_id)
    if not drive:
        raise ValueError(f"Recruitment drive {drive_id} not found.")

    reqs = RecruitmentRequirements(**(drive.extracted_requirements or {}))
    company = reqs.company_name or drive.company_name or "Unspecified Company"
    role = reqs.job_role or drive.job_role or "Unspecified Role"

    raw_dt = reqs.recruitment_datetime or reqs.application_deadline or drive.application_deadline
    tz = "Asia/Kolkata" if (raw_dt and "ist" in raw_dt.lower()) else "UTC"

    if reqs.recruitment_datetime:
        event_type = "RECRUITMENT_EVENT"
        title = f"{company} — {role} Recruitment Drive"
        dt_str = reqs.recruitment_datetime
        description = (
            f"Campus recruitment drive for {company} ({role}).\n"
            f"Venue/Details: {reqs.venue_or_meeting_details or 'TBD'}\n"
            f"Application Deadline: {reqs.application_deadline or 'Not specified'}"
        )
        prepared = True
    elif reqs.application_deadline or drive.application_deadline:
        event_type = "DEADLINE_REMINDER"
        title = f"[Deadline Reminder] {company} — {role}"
        dt_str = reqs.application_deadline or drive.application_deadline
        description = (
            f"Application deadline reminder for {company} ({role}).\n"
            f"Instructions: {reqs.application_instructions or 'Follow placement cell instructions.'}"
        )
        prepared = True
    else:
        event_type = "INSUFFICIENT_SCHEDULING_INFO"
        title = f"{company} — {role}"
        dt_str = None
        description = "No recruitment date or application deadline specified in notice."
        prepared = False

    preview = {
        "drive_id": drive_id,
        "prepared": prepared,
        "event_type": event_type,
        "title": title,
        "company_name": company,
        "job_role": role,
        "datetime": dt_str,
        "timezone": tz,
        "venue_or_meeting_details": reqs.venue_or_meeting_details,
        "description": description,
        "status": "PREVIEW",
    }
    _upsert_memory(session, drive_id, "preparation", "calendar_preview", preview)
    return preview
