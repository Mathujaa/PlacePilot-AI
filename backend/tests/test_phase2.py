from pathlib import Path
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from app import create_app
from app.db import create_db_engine, create_session_factory, init_db, session_scope
from app.importer import import_students_from_csv
from app.models import (
    AgentJob,
    AgentMemory,
    AuditLog,
    EligibilityResult,
    RecruitmentDrive,
    Student,
)
from app.workflow import InvalidStateTransitionError, JobStatus, transition_job_state


@pytest.fixture
def isolated_app(tmp_path):
    db_file = tmp_path / "test_placepilot.db"
    app = create_app(database_url=f"sqlite:///{db_file}")
    return app


def test_database_initialization_and_pragmas(tmp_path):
    db_file = tmp_path / "pragma.db"
    engine = create_db_engine(f"sqlite:///{db_file}")
    init_db(engine)

    with engine.connect() as conn:
        fk = conn.execute(text("PRAGMA foreign_keys;")).scalar()
        jm = conn.execute(text("PRAGMA journal_mode;")).scalar()
        assert fk == 1
        assert str(jm).lower() == "wal"


def test_student_model_constraints(isolated_app):
    sf = isolated_app.extensions["session_factory"]
    with pytest.raises(IntegrityError):
        with session_scope(sf) as session:
            session.add(
                Student(
                    registration_number="BAD001",
                    name="Invalid CGPA",
                    synthetic_email="bad@campus.edu",
                    department="CSE",
                    cgpa=11.5,
                    graduation_year=2026,
                    active_backlogs=0,
                )
            )

    with pytest.raises(IntegrityError):
        with session_scope(sf) as session:
            session.add(
                Student(
                    registration_number="BAD002",
                    name="Negative Backlogs",
                    synthetic_email="bad2@campus.edu",
                    department="CSE",
                    cgpa=8.0,
                    graduation_year=2026,
                    active_backlogs=-1,
                )
            )


def test_csv_import_and_idempotency(isolated_app):
    sf = isolated_app.extensions["session_factory"]
    csv_path = Path(__file__).resolve().parent.parent.parent / "data" / "students.csv"

    with session_scope(sf) as session:
        first = import_students_from_csv(session, csv_path)
        assert first.imported == 32
        assert first.skipped_duplicates == 0
        assert first.errors == []

    with session_scope(sf) as session:
        second = import_students_from_csv(session, csv_path)
        assert second.imported == 0
        assert second.skipped_duplicates == 32
        assert second.errors == []


def test_csv_import_invalid_student_data(isolated_app, tmp_path):
    bad_csv = tmp_path / "bad_students.csv"
    bad_csv.write_text(
        "student_id,name,email,department,cgpa,graduation_year,active_backlogs,skills\n"
        "STU901,Valid Student,valid@campus.edu,CSE,8.5,2026,0,Python\n"
        "STU902,Bad CGPA,bad@campus.edu,CSE,12.0,2026,0,Python\n"
        "STU903,Bad Backlog,bad2@campus.edu,IT,7.5,2026,-2,Java\n",
        encoding="utf-8",
    )
    sf = isolated_app.extensions["session_factory"]
    with session_scope(sf) as session:
        summary = import_students_from_csv(session, bad_csv)
        assert summary.imported == 1
        assert len(summary.errors) == 2


def test_workflow_state_transitions():
    job = AgentJob(
        recruitment_drive_id=1,
        status=JobStatus.QUEUED.value,
        idempotency_key="job-1",
    )
    transition_job_state(job, JobStatus.RUNNING)
    assert job.status == JobStatus.RUNNING.value
    assert job.started_at is not None

    transition_job_state(job, JobStatus.PENDING_APPROVAL)
    transition_job_state(job, JobStatus.APPROVED)
    transition_job_state(job, JobStatus.RUNNING)
    transition_job_state(job, JobStatus.COMPLETED)
    assert job.status == JobStatus.COMPLETED.value
    assert job.completed_at is not None

    with pytest.raises(InvalidStateTransitionError):
        transition_job_state(job, JobStatus.RUNNING)

    rejected_job = AgentJob(
        recruitment_drive_id=2,
        status=JobStatus.REJECTED.value,
        idempotency_key="job-2",
    )
    with pytest.raises(InvalidStateTransitionError):
        transition_job_state(rejected_job, JobStatus.RUNNING)


def test_persistent_memory_and_audit_log_across_restarts(tmp_path):
    db_file = tmp_path / "persist.db"
    db_url = f"sqlite:///{db_file}"

    engine1 = create_db_engine(db_url)
    init_db(engine1)
    sf1 = create_session_factory(engine1)
    with session_scope(sf1) as session:
        drive = RecruitmentDrive(
            company_name="Acme Corp",
            job_role="SDE-1",
            original_notice="Acme Corp hiring SDE-1 with CGPA >= 7.5",
            notice_content_hash="hash-acme-1",
            status="QUEUED",
        )
        session.add(drive)
        session.flush()

        job = AgentJob(
            recruitment_drive_id=drive.id,
            status="QUEUED",
            current_step=2,
            idempotency_key="idem-acme-1",
        )
        session.add(job)
        session.flush()

        session.add(
            AgentMemory(
                recruitment_drive_id=drive.id,
                scope="planner",
                memory_key="last_step",
                structured_value={"step": 2, "note": "Criteria parsed"},
            )
        )
        session.add(
            AuditLog(
                agent_job_id=job.id,
                event_type="STATE_CHANGE",
                action="persist_step",
                decision_summary="Saved step 2",
                status="SUCCESS",
                sanitized_metadata={"step": 2},
            )
        )
    engine1.dispose()

    engine2 = create_db_engine(db_url)
    sf2 = create_session_factory(engine2)
    with session_scope(sf2) as session:
        mem = session.query(AgentMemory).filter_by(memory_key="last_step").one()
        assert mem.structured_value["step"] == 2
        log = session.query(AuditLog).filter_by(event_type="STATE_CHANGE").one()
        assert log.decision_summary == "Saved step 2"
    engine2.dispose()


def test_create_drive_atomic_job_and_duplicate_prevention(isolated_app):
    client = isolated_app.test_client()
    payload = {
        "company_name": "NovaTech",
        "job_role": "SDE-1",
        "original_notice": "NovaTech is hiring 2026 graduates with minimum CGPA 7.5.",
        "application_deadline": "2026-12-16",
    }

    res1 = client.post("/api/drives", json=payload)
    assert res1.status_code == 201
    body1 = res1.get_json()
    drive_id = body1["drive"]["id"]
    job_id = body1["job"]["id"]
    assert body1["job"]["status"] == "QUEUED"

    # Duplicate notice must be rejected with 409 Conflict
    res2 = client.post("/api/drives", json=payload)
    assert res2.status_code == 409
    assert res2.get_json()["existing_drive_id"] == drive_id

    # Audit log and job endpoints
    logs_res = client.get(f"/api/jobs/{job_id}/logs")
    assert logs_res.status_code == 200
    assert len(logs_res.get_json()["logs"]) == 1

    approvals_res = client.get(f"/api/jobs/{job_id}/approvals")
    assert approvals_res.status_code == 200
    assert approvals_res.get_json()["approvals"] == []


def test_api_validation_errors_and_dashboard_stats(isolated_app):
    sf = isolated_app.extensions["session_factory"]
    csv_path = Path(__file__).resolve().parent.parent.parent / "data" / "students.csv"
    with session_scope(sf) as session:
        import_students_from_csv(session, csv_path)

    client = isolated_app.test_client()

    # Empty body -> 400
    assert client.post("/api/drives", data="", content_type="application/json").status_code == 400
    # Too short notice -> 422
    assert client.post("/api/drives", json={"original_notice": "short"}).status_code == 422
    # Missing drive/job -> 404
    assert client.get("/api/drives/9999").status_code == 404
    assert client.get("/api/jobs/9999").status_code == 404

    stats_res = client.get("/api/dashboard/stats")
    assert stats_res.status_code == 200
    stats = stats_res.get_json()
    assert stats["total_students"] == 32
    assert stats["total_drives"] == 0
    assert stats["total_jobs"] == 0
    assert stats["pending_approvals"] == 0
