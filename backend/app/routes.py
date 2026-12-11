import hashlib
from flask import Blueprint, current_app, jsonify, request
from pydantic import ValidationError
from sqlalchemy import func, select
from app.db import session_scope
from app.models import AgentJob, Approval, AuditLog, RecruitmentDrive, Student
from app.schemas import CreateDriveRequest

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
        "phase": 2,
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
            company_name=validated.company_name,
            job_role=validated.job_role,
            original_notice=normalized_notice,
            notice_content_hash=notice_hash,
            application_deadline=validated.application_deadline,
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
