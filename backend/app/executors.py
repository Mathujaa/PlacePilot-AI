import os
import re
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo
from dateutil import parser as dateutil_parser
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import (
    AgentMemory,
    Artifact,
    EligibilityResult,
    RecruitmentDrive,
    Student,
    ToolExecution,
)


FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_spreadsheet_cell(value: Any) -> Any:
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return f"'{value}"
    return value


def get_artifacts_dir(override_dir: str | Path | None = None) -> Path:
    if override_dir is not None:
        p = Path(override_dir)
    else:
        raw = os.getenv("ARTIFACTS_DIR", "artifacts")
        p = Path(raw)
        if not p.is_absolute():
            p = Path(__file__).resolve().parent.parent / p
    p.mkdir(parents=True, exist_ok=True)
    return p


def _mask_email(email: str) -> str:
    if "@" not in email:
        return "***"
    local, domain = email.split("@", 1)
    masked_local = (local[0] + "***") if local else "***"
    return f"{masked_local}@{domain}"


def export_recruitment_sheet_for_drive(
    session: Session,
    drive_id: int,
    job_id: int,
    artifacts_dir: str | Path | None = None,
) -> dict[str, Any]:
    existing = session.scalar(
        select(Artifact).where(
            Artifact.agent_job_id == job_id,
            Artifact.artifact_type == "XLSX_REPORT",
        )
    )
    if existing and Path(existing.file_path).exists():
        return {
            "artifact_id": existing.id,
            "filename": existing.filename,
            "reused": True,
        }

    drive = session.get(RecruitmentDrive, drive_id)
    if not drive:
        raise ValueError(f"Recruitment drive {drive_id} not found.")

    rows = session.execute(
        select(EligibilityResult, Student)
        .join(Student, EligibilityResult.student_id == Student.id)
        .where(EligibilityResult.recruitment_drive_id == drive_id)
        .order_by(Student.registration_number.asc())
    ).all()

    eligible_rows = [(er, s) for er, s in rows if er.eligibility_status == "ELIGIBLE"]
    other_rows = [(er, s) for er, s in rows if er.eligibility_status != "ELIGIBLE"]
    needs_review_count = sum(1 for er, _ in other_rows if er.eligibility_status == "NEEDS_REVIEW")
    ineligible_count = len(other_rows) - needs_review_count
    total = len(rows)
    pct = round((len(eligible_rows) / total) * 100.0, 2) if total > 0 else 0.0

    wb = Workbook()
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    # Sheet 1: Recruitment Summary
    ws1 = wb.active
    ws1.title = "Recruitment Summary"
    ws1.append(["Field", "Value"])
    for cell in ws1[1]:
        cell.fill = header_fill
        cell.font = header_font

    reqs = drive.extracted_requirements or {}
    summary_items = [
        ("Company Name", drive.company_name or reqs.get("company_name") or "N/A"),
        ("Job Role", drive.job_role or reqs.get("job_role") or "N/A"),
        ("Minimum CGPA", reqs.get("minimum_cgpa", "Unspecified")),
        ("Eligible Departments", ", ".join(reqs.get("eligible_departments", [])) or "Unspecified"),
        ("Allowed Graduation Years", ", ".join(map(str, reqs.get("allowed_graduation_years", []))) or "Unspecified"),
        ("Maximum Active Backlogs", reqs.get("maximum_active_backlogs", "Unspecified")),
        ("Total Students Evaluated", total),
        ("Eligible Count", len(eligible_rows)),
        ("Ineligible Count", ineligible_count),
        ("Needs Review Count", needs_review_count),
        ("Eligibility Percentage", f"{pct}%"),
    ]
    for k, v in summary_items:
        ws1.append([sanitize_spreadsheet_cell(k), sanitize_spreadsheet_cell(v)])
    ws1.column_dimensions["A"].width = 30
    ws1.column_dimensions["B"].width = 45

    # Sheet 2: Eligible Students
    ws2 = wb.create_sheet("Eligible Students")
    ws2_headers = [
        "Registration Number",
        "Student Name",
        "Department",
        "CGPA",
        "Graduation Year",
        "Skills",
        "Explanation",
    ]
    ws2.append(ws2_headers)
    for cell in ws2[1]:
        cell.fill = header_fill
        cell.font = header_font
    for er, s in eligible_rows:
        expl = "; ".join((er.reasons or {}).get("explanations", []))
        ws2.append([
            sanitize_spreadsheet_cell(s.registration_number),
            sanitize_spreadsheet_cell(s.name),
            sanitize_spreadsheet_cell(s.department),
            s.cgpa,
            s.graduation_year,
            sanitize_spreadsheet_cell(", ".join(s.skills or [])),
            sanitize_spreadsheet_cell(expl),
        ])
    ws2.auto_filter.ref = f"A1:G{max(1, len(eligible_rows) + 1)}"
    for col in ("A", "B", "C", "D", "E", "F", "G"):
        ws2.column_dimensions[col].width = 22

    # Sheet 3: Ineligible and Review Required
    ws3 = wb.create_sheet("Ineligible & Review")
    ws3_headers = [
        "Registration Number",
        "Student Name",
        "Department",
        "Status",
        "Failed / Missing Criteria",
        "Explanation",
    ]
    ws3.append(ws3_headers)
    for cell in ws3[1]:
        cell.fill = header_fill
        cell.font = header_font
    for er, s in other_rows:
        reasons = er.reasons or {}
        criteria = reasons.get("failed_criteria", []) + reasons.get("missing_information", [])
        expl = "; ".join(reasons.get("explanations", []))
        ws3.append([
            sanitize_spreadsheet_cell(s.registration_number),
            sanitize_spreadsheet_cell(s.name),
            sanitize_spreadsheet_cell(s.department),
            sanitize_spreadsheet_cell(er.eligibility_status),
            sanitize_spreadsheet_cell(", ".join(criteria)),
            sanitize_spreadsheet_cell(expl),
        ])
    ws3.auto_filter.ref = f"A1:F{max(1, len(other_rows) + 1)}"
    for col in ("A", "B", "C", "D", "E", "F"):
        ws3.column_dimensions[col].width = 24

    # Sheet 4: Execution Summary
    ws4 = wb.create_sheet("Execution Summary")
    ws4.append(["Tool Name", "Status", "Started At", "Completed At"])
    for cell in ws4[1]:
        cell.fill = header_fill
        cell.font = header_font
    execs = session.scalars(
        select(ToolExecution).where(ToolExecution.agent_job_id == job_id).order_by(ToolExecution.id.asc())
    ).all()
    for ex in execs:
        ws4.append([
            sanitize_spreadsheet_cell(ex.tool_name),
            sanitize_spreadsheet_cell(ex.status),
            ex.started_at.isoformat() if ex.started_at else "",
            ex.completed_at.isoformat() if ex.completed_at else "",
        ])
    for col in ("A", "B", "C", "D"):
        ws4.column_dimensions[col].width = 26

    out_dir = get_artifacts_dir(artifacts_dir)
    filename = f"drive_{drive_id}_job_{job_id}_eligibility.xlsx"
    file_path = out_dir / filename
    wb.save(file_path)

    artifact = Artifact(
        recruitment_drive_id=drive_id,
        agent_job_id=job_id,
        artifact_type="XLSX_REPORT",
        filename=filename,
        file_path=str(file_path),
        mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        size_bytes=file_path.stat().st_size,
    )
    session.add(artifact)
    session.flush()
    return {
        "artifact_id": artifact.id,
        "filename": filename,
        "reused": False,
    }


def create_calendar_event_for_drive(
    session: Session,
    drive_id: int,
    job_id: int,
    artifacts_dir: str | Path | None = None,
) -> dict[str, Any]:
    existing = session.scalar(
        select(Artifact).where(
            Artifact.agent_job_id == job_id,
            Artifact.artifact_type == "ICS_EVENT",
        )
    )
    if existing and Path(existing.file_path).exists():
        return {
            "artifact_id": existing.id,
            "filename": existing.filename,
            "reused": True,
        }

    mem = session.scalar(
        select(AgentMemory).where(
            AgentMemory.recruitment_drive_id == drive_id,
            AgentMemory.scope == "preparation",
            AgentMemory.memory_key == "calendar_preview",
        )
    )
    preview = mem.structured_value if mem else {}
    if not preview or not preview.get("prepared"):
        return {
            "artifact_id": None,
            "filename": None,
            "skipped": True,
            "reason": "Insufficient scheduling information to generate ICS file.",
        }

    now_utc = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    uid = f"placepilot-drive-{drive_id}-job-{job_id}@placepilot.local"
    summary = (preview.get("title") or "Campus Recruitment Event").replace("\n", " ")
    description = (preview.get("description") or "").replace("\n", "\\n")
    location = (preview.get("venue_or_meeting_details") or "TBD").replace("\n", " ")
    dt_raw = preview.get("datetime") or ""
    tz_name = preview.get("timezone") or "UTC"

    cleaned_dt = re.sub(r"\b(IST|UTC|GMT)\b", "", dt_raw, flags=re.IGNORECASE).strip()
    try:
        parsed_dt = dateutil_parser.parse(cleaned_dt)
    except Exception as exc:
        raise ValueError(f"Unable to parse recruitment datetime '{dt_raw}'; refusing to substitute current time.") from exc

    if parsed_dt.tzinfo is None:
        parsed_dt = parsed_dt.replace(tzinfo=ZoneInfo(tz_name))
    dt_start_utc = parsed_dt.astimezone(timezone.utc)
    dt_end_utc = dt_start_utc + timedelta(hours=1)

    ics_lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//PlacePilot AI//Campus Recruitment//EN",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{now_utc}",
        f"DTSTART:{dt_start_utc.strftime('%Y%m%dT%H%M%SZ')}",
        f"DTEND:{dt_end_utc.strftime('%Y%m%dT%H%M%SZ')}",
        f"SUMMARY:{summary}",
        f"DESCRIPTION:{description}\\nScheduled: {dt_raw} ({tz_name})",
        f"LOCATION:{location}",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    ics_content = "\r\n".join(ics_lines) + "\r\n"

    out_dir = get_artifacts_dir(artifacts_dir)
    filename = f"drive_{drive_id}_job_{job_id}_event.ics"
    file_path = out_dir / filename
    file_path.write_text(ics_content, encoding="utf-8")

    artifact = Artifact(
        recruitment_drive_id=drive_id,
        agent_job_id=job_id,
        artifact_type="ICS_EVENT",
        filename=filename,
        file_path=str(file_path),
        mime_type="text/calendar",
        size_bytes=file_path.stat().st_size,
    )
    session.add(artifact)
    session.flush()
    return {
        "artifact_id": artifact.id,
        "filename": filename,
        "event_type": preview.get("event_type"),
        "reused": False,
    }


def send_test_email_for_drive(
    session: Session,
    drive_id: int,
    job_id: int,
    recipient_override: str | None = None,
    smtp_client_factory: Callable[[str, int], Any] | None = None,
    artifacts_dir: str | Path | None = None,
) -> dict[str, Any]:
    authorized_recipient = os.getenv("DEMO_RECIPIENT_EMAIL", "").strip()
    if recipient_override and recipient_override.strip() != authorized_recipient:
        raise PermissionError("Unauthorized recipient: emails may only be sent to DEMO_RECIPIENT_EMAIL.")

    target_recipient = authorized_recipient or "demo-coordinator@example.com"

    mem = session.scalar(
        select(AgentMemory).where(
            AgentMemory.recruitment_drive_id == drive_id,
            AgentMemory.scope == "preparation",
            AgentMemory.memory_key == "notifications_draft",
        )
    )
    draft_payload = mem.structured_value if mem else {}
    drafts = draft_payload.get("drafts", [])
    sample_subject = (
        drafts[0]["subject"] if drafts else f"[PlacePilot] Recruitment Summary (Drive #{drive_id})"
    )
    sample_body = (
        drafts[0]["body"]
        if drafts
        else f"Automated test notification for Recruitment Drive #{drive_id}."
    )

    smtp_host = os.getenv("SMTP_HOST", "").strip()
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USERNAME", "").strip()
    smtp_pass = os.getenv("SMTP_PASSWORD", "").strip()
    smtp_from = os.getenv("SMTP_FROM_EMAIL", smtp_user or "noreply@placepilot.local").strip()
    smtp_use_tls = os.getenv("SMTP_USE_TLS", "true").lower() == "true"

    msg = EmailMessage()
    msg["Subject"] = sample_subject
    msg["From"] = smtp_from
    msg["To"] = target_recipient
    msg["X-PlacePilot-Draft-Type"] = "Sample Personalized Notification Draft"
    msg.set_content(f"[SAMPLE PERSONALIZED NOTIFICATION DRAFT]\n\n{sample_body}")

    if not smtp_host and smtp_client_factory is None:
        out_dir = get_artifacts_dir(artifacts_dir)
        filename = f"drive_{drive_id}_job_{job_id}_draft.eml"
        file_path = out_dir / filename
        file_path.write_bytes(msg.as_bytes())

        artifact = Artifact(
            recruitment_drive_id=drive_id,
            agent_job_id=job_id,
            artifact_type="EML_DRAFT",
            filename=filename,
            file_path=str(file_path),
            mime_type="message/rfc822",
            size_bytes=file_path.stat().st_size,
        )
        session.add(artifact)
        session.flush()
        return {
            "delivery_status": "DRAFT_CREATED",
            "artifact_id": artifact.id,
            "filename": filename,
            "masked_recipient": _mask_email(target_recipient),
        }

    client = (
        smtp_client_factory(smtp_host, smtp_port)
        if smtp_client_factory is not None
        else smtplib.SMTP(smtp_host, smtp_port, timeout=15)
    )
    try:
        if smtp_use_tls and hasattr(client, "starttls"):
            client.starttls()
        if smtp_user and smtp_pass and hasattr(client, "login"):
            client.login(smtp_user, smtp_pass)
        try:
            client.send_message(msg)
        except Exception as exc:
            raise RuntimeError(
                "Uncertain SMTP delivery outcome; manual reconciliation required."
            ) from exc
    finally:
        if hasattr(client, "quit"):
            try:
                client.quit()
            except Exception:
                pass

    return {
        "delivery_status": "EMAIL_SENT",
        "masked_recipient": _mask_email(target_recipient),
    }
