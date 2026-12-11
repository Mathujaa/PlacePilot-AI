import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path
from flask import Blueprint, current_app, jsonify, request, send_file
from pydantic import ValidationError
from sqlalchemy import func, select
from app.agent import AgentExecutionError, PlacePilotAgent
from app.ai_provider import AIProviderError, GeminiAIProvider
from app.db import session_scope
from app.document_processor import DocumentProcessingError, extract_text_from_upload
from app.eligibility import normalize_department
from app.executors import get_artifacts_dir
from app.models import (
    AgentJob,
    AgentMemory,
    Approval,
    Artifact,
    AuditLog,
    EligibilityResult,
    RecruitmentDrive,
    Student,
    ToolExecution,
)
from app.schemas import CreateDriveRequest
from app.workflow import InvalidStateTransitionError, JobStatus, transition_job_state

api_bp = Blueprint("api", __name__)


def _serialize_student(s: Student) -> dict:
    return {
        "id": s.id,
        "registration_number": s.registration_number,
        "name": s.name,
        "synthetic_email": s.synthetic_email,
        "department": s.department,
        "cgpa": s.cgpa,
        "graduation_year": s.graduation_year,
        "active_backlogs": s.active_backlogs,
        "skills": s.skills,
    }


def _serialize_drive(d: RecruitmentDrive) -> dict:
    return {
        "id": d.id,
        "company_name": d.company_name,
        "job_role": d.job_role,
        "original_notice": d.original_notice,
        "notice_content_hash": d.notice_content_hash,
        "extracted_requirements": d.extracted_requirements,
        "application_deadline": d.application_deadline,
        "status": d.status,
        "created_at": d.created_at.isoformat() if d.created_at else None,
        "updated_at": d.updated_at.isoformat() if d.updated_at else None,
    }


def _serialize_job(j: AgentJob) -> dict:
    return {
        "id": j.id,
        "recruitment_drive_id": j.recruitment_drive_id,
        "status": j.status,
        "execution_plan": j.execution_plan,
        "current_step": j.current_step,
        "idempotency_key": j.idempotency_key,
        "attempt_count": j.attempt_count,
        "max_retries": j.max_retries,
        "error_message": j.error_message,
        "created_at": j.created_at.isoformat() if j.created_at else None,
        "started_at": j.started_at.isoformat() if j.started_at else None,
        "completed_at": j.completed_at.isoformat() if j.completed_at else None,
    }


def _serialize_audit_log(log: AuditLog) -> dict:
    return {
        "id": log.id,
        "agent_job_id": log.agent_job_id,
        "event_type": log.event_type,
        "action": log.action,
        "decision_summary": log.decision_summary,
        "status": log.status,
        "sanitized_metadata": log.sanitized_metadata,
        "created_at": log.created_at.isoformat() if log.created_at else None,
    }


def _serialize_approval(a: Approval) -> dict:
    return {
        "id": a.id,
        "agent_job_id": a.agent_job_id,
        "proposed_actions": a.proposed_actions,
        "action_payload_hash": a.action_payload_hash,
        "status": a.status,
        "approver_id": a.approver_id,
        "decision_at": a.decision_at.isoformat() if a.decision_at else None,
        "reason": a.reason,
        "created_at": a.created_at.isoformat() if a.created_at else None,
    }


@api_bp.get("/api/health")
def health_check():
    return jsonify({
        "status": "ok",
        "service": "PlacePilot AI Backend",
        "phase": 6,
    }), 200


@api_bp.get("/api/students")
def list_students():
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        students = session.scalars(select(Student).order_by(Student.registration_number)).all()
        return jsonify({
            "students": [_serialize_student(s) for s in students],
            "total": len(students),
        }), 200


@api_bp.get("/api/drives")
def list_drives():
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        drives = session.scalars(select(RecruitmentDrive).order_by(RecruitmentDrive.id.desc())).all()
        return jsonify({
            "drives": [_serialize_drive(d) for d in drives],
            "total": len(drives),
        }), 200


@api_bp.get("/api/drives/<int:drive_id>")
def get_drive(drive_id: int):
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        drive = session.get(RecruitmentDrive, drive_id)
        if not drive:
            return jsonify({"error": "Not Found", "message": "Recruitment drive not found"}), 404
        return jsonify({"drive": _serialize_drive(drive)}), 200


@api_bp.post("/api/drives")
def create_drive():
    if request.content_type and "multipart/form-data" in request.content_type:
        uploaded = request.files.get("file")
        if uploaded is None:
            return jsonify({"error": "Bad Request", "message": "File is required in multipart upload"}), 400
        try:
            normalized_notice = extract_text_from_upload(uploaded.filename or "", uploaded.read())
        except DocumentProcessingError as exc:
            return jsonify({"error": "Validation Error", "message": str(exc)}), 422
        company_name = request.form.get("company_name") or None
        job_role = request.form.get("job_role") or None
        application_deadline = request.form.get("application_deadline") or None
    else:
        payload = request.get_json(silent=True)
        if payload is None:
            return jsonify({"error": "Bad Request", "message": "JSON body is required"}), 400

        try:
            validated = CreateDriveRequest(**payload)
        except ValidationError as exc:
            return jsonify({
                "error": "Validation Error",
                "message": "Invalid recruitment drive payload",
                "details": exc.errors(include_url=False, include_context=False),
            }), 422

        normalized_notice = validated.original_notice.strip()
        company_name = validated.company_name
        job_role = validated.job_role
        application_deadline = validated.application_deadline

    notice_hash = hashlib.sha256(normalized_notice.encode("utf-8")).hexdigest()
    idempotency_key = f"drive:{notice_hash}"

    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        existing = session.scalar(
            select(RecruitmentDrive).where(RecruitmentDrive.notice_content_hash == notice_hash)
        )
        if existing:
            return jsonify({
                "error": "Conflict",
                "message": "Duplicate recruitment notice detected",
                "existing_drive_id": existing.id,
            }), 409

        drive = RecruitmentDrive(
            company_name=company_name,
            job_role=job_role,
            original_notice=normalized_notice,
            notice_content_hash=notice_hash,
            application_deadline=application_deadline,
            status="QUEUED",
        )
        session.add(drive)
        session.flush()

        job = AgentJob(
            recruitment_drive_id=drive.id,
            status="QUEUED",
            current_step=0,
            idempotency_key=idempotency_key,
        )
        session.add(job)
        session.flush()

        audit = AuditLog(
            agent_job_id=job.id,
            event_type="DRIVE_CREATED",
            action="create_drive_and_queue_job",
            decision_summary="Recruitment notice ingested and queued for processing.",
            status="SUCCESS",
            sanitized_metadata={
                "drive_id": drive.id,
                "notice_hash": notice_hash,
            },
        )
        session.add(audit)
        session.flush()

        return jsonify({
            "drive": _serialize_drive(drive),
            "job": _serialize_job(job),
        }), 201


@api_bp.get("/api/jobs")
def list_jobs():
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        jobs = session.scalars(select(AgentJob).order_by(AgentJob.id.desc())).all()
        return jsonify({
            "jobs": [_serialize_job(j) for j in jobs],
            "total": len(jobs),
        }), 200


@api_bp.get("/api/jobs/<int:job_id>")
def get_job(job_id: int):
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        job = session.get(AgentJob, job_id)
        if not job:
            return jsonify({"error": "Not Found", "message": "Agent job not found"}), 404
        return jsonify({"job": _serialize_job(job)}), 200


@api_bp.get("/api/jobs/<int:job_id>/logs")
def get_job_logs(job_id: int):
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        job = session.get(AgentJob, job_id)
        if not job:
            return jsonify({"error": "Not Found", "message": "Agent job not found"}), 404
        logs = session.scalars(
            select(AuditLog).where(AuditLog.agent_job_id == job_id).order_by(AuditLog.id.asc())
        ).all()
        return jsonify({
            "job_id": job_id,
            "logs": [_serialize_audit_log(log) for log in logs],
        }), 200


@api_bp.get("/api/jobs/<int:job_id>/approvals")
def get_job_approvals(job_id: int):
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        job = session.get(AgentJob, job_id)
        if not job:
            return jsonify({"error": "Not Found", "message": "Agent job not found"}), 404
        approvals = session.scalars(
            select(Approval).where(Approval.agent_job_id == job_id).order_by(Approval.id.asc())
        ).all()
        return jsonify({
            "job_id": job_id,
            "approvals": [_serialize_approval(a) for a in approvals],
        }), 200


@api_bp.get("/api/dashboard/stats")
def dashboard_stats():
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        total_students = session.scalar(select(func.count(Student.id))) or 0
        total_drives = session.scalar(select(func.count(RecruitmentDrive.id))) or 0
        total_jobs = session.scalar(select(func.count(AgentJob.id))) or 0
        pending_approvals = session.scalar(
            select(func.count(Approval.id)).where(Approval.status == "PENDING_APPROVAL")
        ) or 0

        job_status_rows = session.execute(
            select(AgentJob.status, func.count(AgentJob.id)).group_by(AgentJob.status)
        ).all()
        jobs_by_status = {status: count for status, count in job_status_rows}

        return jsonify({
            "total_students": total_students,
            "total_drives": total_drives,
            "total_jobs": total_jobs,
            "pending_approvals": pending_approvals,
            "jobs_by_status": jobs_by_status,
        }), 200


@api_bp.post("/api/drives/<int:drive_id>/analyze")
def analyze_drive(drive_id: int):
    sf = current_app.extensions["session_factory"]
    provider = current_app.extensions.get("ai_provider")
    if provider is None:
        try:
            provider = GeminiAIProvider()
        except AIProviderError as exc:
            return jsonify({"error": "AI Configuration Error", "message": str(exc)}), 503

    agent = PlacePilotAgent(ai_provider=provider)
    with session_scope(sf) as session:
        drive = session.get(RecruitmentDrive, drive_id)
        if not drive:
            return jsonify({"error": "Not Found", "message": "Recruitment drive not found"}), 404
        job = session.scalar(
            select(AgentJob).where(AgentJob.recruitment_drive_id == drive_id).order_by(AgentJob.id.desc())
        )
        if not job:
            return jsonify({"error": "Not Found", "message": "Associated agent job not found"}), 404

        try:
            result = agent.analyze_and_plan(session, drive, job)
        except AgentExecutionError as exc:
            return jsonify({"error": "Agent Execution Error", "message": str(exc)}), 422

        return jsonify({
            "drive": _serialize_drive(drive),
            "job": _serialize_job(job),
            "result": result,
        }), 200


@api_bp.get("/api/drives/<int:drive_id>/requirements")
def get_drive_requirements(drive_id: int):
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        drive = session.get(RecruitmentDrive, drive_id)
        if not drive:
            return jsonify({"error": "Not Found", "message": "Recruitment drive not found"}), 404
        return jsonify({
            "drive_id": drive.id,
            "extracted_requirements": drive.extracted_requirements,
        }), 200


@api_bp.get("/api/jobs/<int:job_id>/plan")
def get_job_plan(job_id: int):
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        job = session.get(AgentJob, job_id)
        if not job:
            return jsonify({"error": "Not Found", "message": "Agent job not found"}), 404
        return jsonify({
            "job_id": job.id,
            "status": job.status,
            "current_step": job.current_step,
            "execution_plan": job.execution_plan,
        }), 200


@api_bp.get("/api/jobs/<int:job_id>/tools")
def get_job_tools(job_id: int):
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        job = session.get(AgentJob, job_id)
        if not job:
            return jsonify({"error": "Not Found", "message": "Agent job not found"}), 404
        execs = session.scalars(
            select(ToolExecution).where(ToolExecution.agent_job_id == job_id).order_by(ToolExecution.id.asc())
        ).all()
        return jsonify({
            "job_id": job.id,
            "tool_executions": [
                {
                    "id": e.id,
                    "tool_name": e.tool_name,
                    "validated_input": e.validated_input,
                    "output": e.output,
                    "status": e.status,
                    "idempotency_key": e.idempotency_key,
                    "error_details": e.error_details,
                    "started_at": e.started_at.isoformat() if e.started_at else None,
                    "completed_at": e.completed_at.isoformat() if e.completed_at else None,
                }
                for e in execs
            ],
        }), 200


@api_bp.get("/api/drives/<int:drive_id>/eligibility")
def get_drive_eligibility(drive_id: int):
    status_filter = request.args.get("status")
    dept_filter = normalize_department(request.args.get("department"))

    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        drive = session.get(RecruitmentDrive, drive_id)
        if not drive:
            return jsonify({"error": "Not Found", "message": "Recruitment drive not found"}), 404

        stmt = (
            select(EligibilityResult, Student)
            .join(Student, EligibilityResult.student_id == Student.id)
            .where(EligibilityResult.recruitment_drive_id == drive_id)
            .order_by(Student.registration_number.asc())
        )
        if status_filter:
            stmt = stmt.where(EligibilityResult.eligibility_status == status_filter.upper())

        rows = session.execute(stmt).all()
        results = []
        for er, student in rows:
            if dept_filter and normalize_department(student.department) != dept_filter:
                continue
            results.append({
                "student_id": student.id,
                "registration_number": student.registration_number,
                "name": student.name,
                "department": student.department,
                "cgpa": student.cgpa,
                "graduation_year": student.graduation_year,
                "active_backlogs": student.active_backlogs,
                "eligibility_status": er.eligibility_status,
                "reasons": er.reasons,
                "evaluated_at": er.evaluated_at.isoformat() if er.evaluated_at else None,
            })

        return jsonify({
            "drive_id": drive_id,
            "total": len(results),
            "results": results,
        }), 200


@api_bp.get("/api/drives/<int:drive_id>/eligibility/summary")
def get_drive_eligibility_summary(drive_id: int):
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        drive = session.get(RecruitmentDrive, drive_id)
        if not drive:
            return jsonify({"error": "Not Found", "message": "Recruitment drive not found"}), 404

        rows = session.execute(
            select(EligibilityResult, Student)
            .join(Student, EligibilityResult.student_id == Student.id)
            .where(EligibilityResult.recruitment_drive_id == drive_id)
        ).all()

        total = len(rows)
        eligible = 0
        ineligible = 0
        needs_review = 0
        dept_breakdown: dict[str, dict[str, int]] = {}
        criteria_failures: dict[str, int] = {}

        for er, student in rows:
            st = er.eligibility_status
            if st == "ELIGIBLE":
                eligible += 1
            elif st == "INELIGIBLE":
                ineligible += 1
            else:
                needs_review += 1

            dept = normalize_department(student.department) or "UNKNOWN"
            if dept not in dept_breakdown:
                dept_breakdown[dept] = {"ELIGIBLE": 0, "INELIGIBLE": 0, "NEEDS_REVIEW": 0}
            dept_breakdown[dept][st] += 1

            for fc in (er.reasons or {}).get("failed_criteria", []):
                criteria_failures[fc] = criteria_failures.get(fc, 0) + 1

        pct = round((eligible / total) * 100.0, 2) if total > 0 else 0.0
        return jsonify({
            "drive_id": drive_id,
            "total_evaluated": total,
            "eligible_count": eligible,
            "ineligible_count": ineligible,
            "needs_review_count": needs_review,
            "eligibility_percentage": pct,
            "department_breakdown": dept_breakdown,
            "criteria_failure_counts": criteria_failures,
        }), 200


@api_bp.get("/api/drives/<int:drive_id>/notifications")
def get_drive_notifications(drive_id: int):
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        drive = session.get(RecruitmentDrive, drive_id)
        if not drive:
            return jsonify({"error": "Not Found", "message": "Recruitment drive not found"}), 404
        mem = session.scalar(
            select(AgentMemory).where(
                AgentMemory.recruitment_drive_id == drive_id,
                AgentMemory.scope == "preparation",
                AgentMemory.memory_key == "notifications_draft",
            )
        )
        return jsonify(
            mem.structured_value if mem else {"drive_id": drive_id, "total_drafts": 0, "drafts": []}
        ), 200


@api_bp.get("/api/drives/<int:drive_id>/calendar-preview")
def get_drive_calendar_preview(drive_id: int):
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        drive = session.get(RecruitmentDrive, drive_id)
        if not drive:
            return jsonify({"error": "Not Found", "message": "Recruitment drive not found"}), 404
        mem = session.scalar(
            select(AgentMemory).where(
                AgentMemory.recruitment_drive_id == drive_id,
                AgentMemory.scope == "preparation",
                AgentMemory.memory_key == "calendar_preview",
            )
        )
        return jsonify(
            mem.structured_value if mem else {"drive_id": drive_id, "prepared": False}
        ), 200


def _require_coordinator_auth():
    expected = os.getenv("COORDINATOR_TOKEN", "").strip()
    provided = (request.headers.get("X-Coordinator-Token") or "").strip()
    if not expected or provided != expected:
        return jsonify({"error": "Unauthorized", "message": "Valid coordinator token required"}), 401
    return None


@api_bp.get("/api/approvals/pending")
def list_pending_approvals():
    from app.reporting import recover_legacy_pending_approvals
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        recover_legacy_pending_approvals(session)
        rows = session.scalars(
            select(Approval).where(Approval.status == "PENDING_APPROVAL").order_by(Approval.id.asc())
        ).all()
        return jsonify({"approvals": [_serialize_approval(a) for a in rows], "total": len(rows)}), 200


@api_bp.get("/api/approvals/<int:approval_id>")
def get_approval(approval_id: int):
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        approval = session.get(Approval, approval_id)
        if not approval:
            return jsonify({"error": "Not Found", "message": "Approval not found"}), 404
        return jsonify({"approval": _serialize_approval(approval)}), 200


@api_bp.post("/api/approvals/<int:approval_id>/approve")
def approve_action(approval_id: int):
    auth_err = _require_coordinator_auth()
    if auth_err:
        return auth_err

    body = request.get_json(silent=True) or {}
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        approval = session.get(Approval, approval_id)
        if not approval:
            return jsonify({"error": "Not Found", "message": "Approval not found"}), 404
        if approval.status != "PENDING_APPROVAL":
            return jsonify({"error": "Conflict", "message": f"Approval already {approval.status}"}), 409

        job = session.get(AgentJob, approval.agent_job_id)
        if not job or job.status != JobStatus.PENDING_APPROVAL.value:
            return jsonify({"error": "Conflict", "message": "Job is not awaiting approval"}), 409

        approval.status = "APPROVED"
        approval.approver_id = body.get("approver_id") or "coordinator"
        approval.reason = body.get("reason")
        approval.decision_at = datetime.now(timezone.utc)

        transition_job_state(job, JobStatus.APPROVED)
        drive = session.get(RecruitmentDrive, job.recruitment_drive_id)
        if drive:
            drive.status = JobStatus.APPROVED.value
            acts = approval.proposed_actions or []
            if any(a.get("type") == "REQUIREMENTS_REVIEW" for a in acts):
                reqs = dict(drive.extracted_requirements or {})
                if isinstance(body.get("updated_requirements"), dict):
                    reqs.update(body["updated_requirements"])
                reqs["needs_coordinator_review"] = False
                drive.extracted_requirements = reqs

        session.add(
            AuditLog(
                agent_job_id=job.id,
                event_type="APPROVAL_DECISION",
                action="approve",
                decision_summary=f"Approved by {approval.approver_id}.",
                status="SUCCESS",
                sanitized_metadata={"approval_id": approval.id},
            )
        )
        session.flush()
        return jsonify({"approval": _serialize_approval(approval), "job": _serialize_job(job)}), 200


@api_bp.post("/api/approvals/<int:approval_id>/reject")
def reject_action(approval_id: int):
    auth_err = _require_coordinator_auth()
    if auth_err:
        return auth_err

    body = request.get_json(silent=True) or {}
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        approval = session.get(Approval, approval_id)
        if not approval:
            return jsonify({"error": "Not Found", "message": "Approval not found"}), 404
        if approval.status != "PENDING_APPROVAL":
            return jsonify({"error": "Conflict", "message": f"Approval already {approval.status}"}), 409

        job = session.get(AgentJob, approval.agent_job_id)
        if not job or job.status != JobStatus.PENDING_APPROVAL.value:
            return jsonify({"error": "Conflict", "message": "Job is not awaiting approval"}), 409

        approval.status = "REJECTED"
        approval.approver_id = body.get("approver_id") or "coordinator"
        approval.reason = body.get("reason") or "Rejected by coordinator"
        approval.decision_at = datetime.now(timezone.utc)

        transition_job_state(job, JobStatus.REJECTED)
        drive = session.get(RecruitmentDrive, job.recruitment_drive_id)
        if drive:
            drive.status = JobStatus.REJECTED.value

        session.add(
            AuditLog(
                agent_job_id=job.id,
                event_type="APPROVAL_DECISION",
                action="reject",
                decision_summary=f"Rejected by {approval.approver_id}.",
                status="SUCCESS",
                sanitized_metadata={"approval_id": approval.id},
            )
        )
        session.flush()
        return jsonify({"approval": _serialize_approval(approval), "job": _serialize_job(job)}), 200


@api_bp.post("/api/jobs/<int:job_id>/resume")
def resume_approved_job(job_id: int):
    auth_err = _require_coordinator_auth()
    if auth_err:
        return auth_err

    provider = current_app.extensions.get("ai_provider")
    if provider is None:
        try:
            provider = GeminiAIProvider()
        except AIProviderError as exc:
            return jsonify({"error": "AI Configuration Error", "message": str(exc)}), 503

    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        job = session.get(AgentJob, job_id)
        if not job:
            return jsonify({"error": "Not Found", "message": "Agent job not found"}), 404
        if job.status != JobStatus.APPROVED.value:
            return jsonify({"error": "Conflict", "message": f"Cannot resume job in state {job.status}"}), 409

        drive = session.get(RecruitmentDrive, job.recruitment_drive_id)
        agent = PlacePilotAgent(ai_provider=provider)
        try:
            result = agent.analyze_and_plan(session, drive, job)
        except (AgentExecutionError, InvalidStateTransitionError) as exc:
            return jsonify({"error": "Agent Execution Error", "message": str(exc)}), 422

        return jsonify({"job": _serialize_job(job), "result": result}), 200


@api_bp.get("/api/drives/<int:drive_id>/artifacts")
def list_drive_artifacts(drive_id: int):
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        drive = session.get(RecruitmentDrive, drive_id)
        if not drive:
            return jsonify({"error": "Not Found", "message": "Recruitment drive not found"}), 404
        items = session.scalars(
            select(Artifact).where(Artifact.recruitment_drive_id == drive_id).order_by(Artifact.id.asc())
        ).all()
        return jsonify({
            "drive_id": drive_id,
            "artifacts": [
                {
                    "id": a.id,
                    "artifact_type": a.artifact_type,
                    "filename": a.filename,
                    "mime_type": a.mime_type,
                    "size_bytes": a.size_bytes,
                    "created_at": a.created_at.isoformat() if a.created_at else None,
                }
                for a in items
            ],
        }), 200


@api_bp.get("/api/artifacts/<int:artifact_id>/download")
def download_artifact(artifact_id: int):
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        artifact = session.get(Artifact, artifact_id)
        if not artifact:
            return jsonify({"error": "Not Found", "message": "Artifact not found"}), 404

        base_dir = get_artifacts_dir().resolve()
        target_path = Path(artifact.file_path).resolve()
        try:
            target_path.relative_to(base_dir)
        except ValueError:
            return jsonify({"error": "Forbidden", "message": "Invalid artifact path"}), 403

        if not target_path.exists():
            return jsonify({"error": "Not Found", "message": "Artifact file missing on disk"}), 404

        return send_file(
            target_path,
            mimetype=artifact.mime_type,
            as_attachment=True,
            download_name=artifact.filename,
        )


@api_bp.get("/api/jobs/<int:job_id>/report")
def get_job_report(job_id: int):
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        job = session.get(AgentJob, job_id)
        if not job:
            return jsonify({"error": "Not Found", "message": "Agent job not found"}), 404
        mem = session.scalar(
            select(AgentMemory).where(
                AgentMemory.recruitment_drive_id == job.recruitment_drive_id,
                AgentMemory.scope == "reporting",
                AgentMemory.memory_key == "execution_report",
            )
        )
        if not mem:
            return jsonify({"error": "Not Found", "message": "Execution report not generated yet"}), 404
        return jsonify({"job_id": job_id, "report": mem.structured_value}), 200


@api_bp.get("/api/worker/status")
def worker_status():
    ttl = int(os.getenv("WORKER_HEARTBEAT_TTL_SECONDS", "15"))
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        heartbeats = session.scalars(
            select(AgentMemory).where(
                AgentMemory.recruitment_drive_id.is_(None),
                AgentMemory.scope == "worker",
            )
        ).all()

        now = datetime.now(timezone.utc)
        latest_hb: str | None = None
        online = False
        for hb in heartbeats:
            val = hb.structured_value or {}
            ts_str = val.get("last_heartbeat")
            if ts_str:
                ts = datetime.fromisoformat(ts_str)
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                if latest_hb is None or ts_str > latest_hb:
                    latest_hb = ts_str
                if (now - ts).total_seconds() <= ttl:
                    online = True

        rows = session.execute(
            select(AgentJob.status, func.count(AgentJob.id)).group_by(AgentJob.status)
        ).all()
        counts = {s: c for s, c in rows}

        return jsonify({
            "worker_status": "ONLINE" if online else "OFFLINE",
            "last_heartbeat": latest_hb,
            "queued_jobs": counts.get("QUEUED", 0),
            "running_jobs": counts.get("RUNNING", 0),
            "pending_approvals": counts.get("PENDING_APPROVAL", 0),
            "completed_jobs": counts.get("COMPLETED", 0),
            "failed_jobs": counts.get("FAILED", 0),
        }), 200


@api_bp.get("/api/jobs/<int:job_id>/progress")
def job_progress(job_id: int):
    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        job = session.get(AgentJob, job_id)
        if not job:
            return jsonify({"error": "Not Found", "message": "Agent job not found"}), 404

        steps = (job.execution_plan or {}).get("steps", [])
        total_steps = len(steps)
        completed_steps = min(
            total_steps,
            max(job.current_step, sum(1 for s in steps if s.get("status") == "COMPLETED")),
        )
        pct = round((completed_steps / total_steps) * 100.0, 2) if total_steps > 0 else 0.0

        duration = None
        if job.started_at:
            end_ts = job.completed_at or datetime.now(timezone.utc)
            s_ts = job.started_at if job.started_at.tzinfo else job.started_at.replace(tzinfo=timezone.utc)
            e_ts = end_ts if end_ts.tzinfo else end_ts.replace(tzinfo=timezone.utc)
            duration = round((e_ts - s_ts).total_seconds(), 3)

        return jsonify({
            "job_id": job.id,
            "status": job.status,
            "current_step": job.current_step,
            "last_completed_step": job.last_completed_step,
            "completed_steps": completed_steps,
            "total_steps": total_steps,
            "progress_percentage": pct,
            "execution_duration_seconds": duration,
            "attempt_count": job.attempt_count,
            "max_retries": job.max_retries,
            "error_message": job.error_message,
        }), 200


@api_bp.post("/api/jobs/<int:job_id>/retry")
def retry_failed_job(job_id: int):
    auth_err = _require_coordinator_auth()
    if auth_err:
        return auth_err

    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        job = session.get(AgentJob, job_id)
        if not job:
            return jsonify({"error": "Not Found", "message": "Agent job not found"}), 404
        if job.status != JobStatus.FAILED.value:
            return jsonify({"error": "Conflict", "message": f"Only FAILED jobs can be retried (current: {job.status})"}), 409

        transition_job_state(job, JobStatus.QUEUED)
        job.next_retry_at = None
        job.attempt_count = 0
        drive = session.get(RecruitmentDrive, job.recruitment_drive_id)
        if drive:
            drive.status = JobStatus.QUEUED.value

        session.add(
            AuditLog(
                agent_job_id=job.id,
                event_type="MANUAL_RETRY",
                action="retry_job",
                decision_summary="Coordinator manually queued failed job for retry.",
                status="SUCCESS",
            )
        )
        session.flush()
        return jsonify({"job": _serialize_job(job)}), 200


@api_bp.post("/api/jobs/<int:job_id>/cancel")
def cancel_job(job_id: int):
    auth_err = _require_coordinator_auth()
    if auth_err:
        return auth_err

    sf = current_app.extensions["session_factory"]
    with session_scope(sf) as session:
        job = session.get(AgentJob, job_id)
        if not job:
            return jsonify({"error": "Not Found", "message": "Agent job not found"}), 404
        try:
            transition_job_state(job, JobStatus.CANCELLED)
        except InvalidStateTransitionError as exc:
            return jsonify({"error": "Conflict", "message": str(exc)}), 409

        drive = session.get(RecruitmentDrive, job.recruitment_drive_id)
        if drive:
            drive.status = JobStatus.CANCELLED.value

        session.add(
            AuditLog(
                agent_job_id=job.id,
                event_type="JOB_CANCELLED",
                action="cancel_job",
                decision_summary="Coordinator cancelled job.",
                status="SUCCESS",
            )
        )
        session.flush()
        return jsonify({"job": _serialize_job(job)}), 200
