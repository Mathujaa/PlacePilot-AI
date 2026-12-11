from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from app import create_app
from app.ai_provider import MockAIProvider
from app.db import session_scope
from app.executors import send_test_email_for_drive
from app.importer import import_students_from_csv
from app.models import AgentJob, AuditLog
from app.worker import claim_next_job, process_one_job, record_worker_heartbeat


@pytest.fixture
def phase6_app(tmp_path, monkeypatch):
    artifacts_dir = tmp_path / "artifacts"
    monkeypatch.setenv("COORDINATOR_TOKEN", "secret-coord-token")
    monkeypatch.setenv("ARTIFACTS_DIR", str(artifacts_dir))
    monkeypatch.setenv("DEMO_RECIPIENT_EMAIL", "demo-coord@example.com")
    monkeypatch.setenv("WORKER_HEARTBEAT_TTL_SECONDS", "15")
    monkeypatch.delenv("SMTP_HOST", raising=False)

    db_file = tmp_path / "phase6.db"
    app = create_app(database_url=f"sqlite:///{db_file}")
    sf = app.extensions["session_factory"]
    csv_path = Path(__file__).resolve().parent.parent.parent / "data" / "students.csv"
    with session_scope(sf) as session:
        import_students_from_csv(session, csv_path)
    return app


def test_worker_discovery_atomic_claim_and_auto_resume(phase6_app):
    client = phase6_app.test_client()
    sf = phase6_app.extensions["session_factory"]
    provider = MockAIProvider(mode="valid")

    # Initially worker is OFFLINE
    ws0 = client.get("/api/worker/status").get_json()
    assert ws0["worker_status"] == "OFFLINE"

    notice_path = Path(__file__).resolve().parent.parent.parent / "data" / "sample_notice.txt"
    c_res = client.post("/api/drives", json={"original_notice": notice_path.read_text(encoding="utf-8")})
    assert c_res.status_code == 201
    job_id = c_res.get_json()["job"]["id"]

    # Worker processes QUEUED job -> pauses at PENDING_APPROVAL
    worked = process_one_job(sf, provider, worker_id="worker-1")
    assert worked is True

    ws1 = client.get("/api/worker/status").get_json()
    assert ws1["worker_status"] == "ONLINE"
    assert ws1["pending_approvals"] == 1

    # Second worker finds nothing to claim
    assert process_one_job(sf, provider, worker_id="worker-2") is False

    # Coordinator approves
    approval_id = client.get("/api/approvals/pending").get_json()["approvals"][0]["id"]
    client.post(
        f"/api/approvals/{approval_id}/approve",
        headers={"X-Coordinator-Token": "secret-coord-token"},
    )

    # Worker automatically discovers APPROVED job and completes it
    worked2 = process_one_job(sf, provider, worker_id="worker-1")
    assert worked2 is True

    prog = client.get(f"/api/jobs/{job_id}/progress").get_json()
    assert prog["status"] == "COMPLETED"
    assert prog["progress_percentage"] == 100.0


def test_expired_lease_recovery(phase6_app):
    client = phase6_app.test_client()
    sf = phase6_app.extensions["session_factory"]

    c_res = client.post(
        "/api/drives",
        json={"original_notice": "NovaTech hiring 2026 CSE students with CGPA >= 7.5."},
    )
    job_id = c_res.get_json()["job"]["id"]

    # Simulate worker-dead claiming job with expired lease
    with session_scope(sf) as session:
        job = session.get(AgentJob, job_id)
        job.status = "RUNNING"
        job.worker_id = "worker-dead"
        job.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=30)

    with session_scope(sf) as session:
        claimed = claim_next_job(session, "worker-recovery", lease_seconds=60)
        assert claimed is not None
        assert claimed[0] == job_id
        assert claimed[1] is True  # is_recovery


def test_transient_retry_and_max_retries(phase6_app):
    client = phase6_app.test_client()
    sf = phase6_app.extensions["session_factory"]
    timeout_provider = MockAIProvider(mode="timeout")

    c_res = client.post(
        "/api/drives",
        json={"original_notice": "Timeout Corp hiring 2026 batch with CGPA >= 7.0."},
    )
    job_id = c_res.get_json()["job"]["id"]

    # Attempt 1 -> transient timeout -> retry scheduled
    process_one_job(sf, timeout_provider, worker_id="worker-1")
    with session_scope(sf) as session:
        job = session.get(AgentJob, job_id)
        assert job.status == "QUEUED"
        assert job.attempt_count == 1
        assert job.next_retry_at is not None
        # Force max_retries reached
        job.attempt_count = job.max_retries
        job.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)

    # Next failure exceeds max_retries -> FAILED permanently
    process_one_job(sf, timeout_provider, worker_id="worker-1")
    with session_scope(sf) as session:
        job = session.get(AgentJob, job_id)
        assert job.status == "FAILED"


def test_uncertain_smtp_outcome_not_retried(phase6_app, monkeypatch):
    sf = phase6_app.extensions["session_factory"]

    class BrokenSMTP:
        def __init__(self, host, port):
            pass

        def starttls(self):
            pass

        def send_message(self, msg):
            raise ConnectionResetError("Connection dropped mid-send")

        def quit(self):
            pass

    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    with session_scope(sf) as session:
        with pytest.raises(RuntimeError, match="manual reconciliation required"):
            send_test_email_for_drive(session, 1, 1, smtp_client_factory=BrokenSMTP)


def test_authorized_retry_and_cancel_endpoints(phase6_app):
    client = phase6_app.test_client()
    sf = phase6_app.extensions["session_factory"]

    c_res = client.post(
        "/api/drives",
        json={"original_notice": "CancelTest Corp hiring 2026 batch with CGPA >= 7.5."},
    )
    job_id = c_res.get_json()["job"]["id"]

    # Unauthorized cancel/retry -> 401
    assert client.post(f"/api/jobs/{job_id}/cancel").status_code == 401
    assert client.post(f"/api/jobs/{job_id}/retry").status_code == 401

    # Authorized cancel -> 200
    cancel_res = client.post(
        f"/api/jobs/{job_id}/cancel",
        headers={"X-Coordinator-Token": "secret-coord-token"},
    )
    assert cancel_res.status_code == 200
    assert cancel_res.get_json()["job"]["status"] == "CANCELLED"

    # Cannot retry CANCELLED job -> 409
    assert (
        client.post(
            f"/api/jobs/{job_id}/retry",
            headers={"X-Coordinator-Token": "secret-coord-token"},
        ).status_code
        == 409
    )


def test_requirements_review_does_not_loop_and_enforces_external_approval(phase6_app):
    client = phase6_app.test_client()
    sf = phase6_app.extensions["session_factory"]
    ambig_provider = MockAIProvider(mode="ambiguous")
    valid_provider = MockAIProvider(mode="valid")

    c_res = client.post(
        "/api/drives",
        json={"original_notice": "Ambiguous Corp hiring interns for upcoming season."},
    )
    job_id = c_res.get_json()["job"]["id"]

    # 1. Worker pauses for REQUIREMENTS_REVIEW
    assert process_one_job(sf, ambig_provider, worker_id="worker-1") is True
    p1 = client.get(f"/api/jobs/{job_id}/progress").get_json()
    assert p1["status"] == "PENDING_APPROVAL"

    # 2. Coordinator approves REQUIREMENTS_REVIEW
    app1_id = client.get("/api/approvals/pending").get_json()["approvals"][0]["id"]
    client.post(
        f"/api/approvals/{app1_id}/approve",
        headers={"X-Coordinator-Token": "secret-coord-token"},
    )

    # 3. Worker resumes, executes safe tools, and pauses at EXTERNAL_ACTIONS approval (no loop!)
    assert process_one_job(sf, valid_provider, worker_id="worker-1") is True
    p2 = client.get(f"/api/jobs/{job_id}/progress").get_json()
    assert p2["status"] == "PENDING_APPROVAL"
    assert p2["completed_steps"] > 0

    # 4. Coordinator approves EXTERNAL_ACTIONS
    app2_id = client.get("/api/approvals/pending").get_json()["approvals"][0]["id"]
    assert app2_id != app1_id
    client.post(
        f"/api/approvals/{app2_id}/approve",
        headers={"X-Coordinator-Token": "secret-coord-token"},
    )

    # 5. Worker completes the job
    assert process_one_job(sf, valid_provider, worker_id="worker-1") is True
    p3 = client.get(f"/api/jobs/{job_id}/progress").get_json()
    assert p3["status"] == "COMPLETED"


def test_legacy_pending_approval_recovery(phase6_app):
    client = phase6_app.test_client()
    sf = phase6_app.extensions["session_factory"]
    from app.models import Approval, RecruitmentDrive

    c_res = client.post(
        "/api/drives",
        json={"original_notice": "Legacy Corp hiring 2026 batch."},
    )
    drive_id = c_res.get_json()["drive"]["id"]
    job_id = c_res.get_json()["job"]["id"]

    # Simulate legacy state: job PENDING_APPROVAL at step 0, needs_coordinator_review=True,
    # and a legacy APPROVED external-actions record
    with session_scope(sf) as session:
        drive = session.get(RecruitmentDrive, drive_id)
        drive.extracted_requirements = {
            "company_name": "Legacy Corp",
            "needs_coordinator_review": True,
            "missing_or_ambiguous_fields": ["minimum_cgpa"],
        }
        job = session.get(AgentJob, job_id)
        job.status = "PENDING_APPROVAL"
        job.current_step = 0
        session.add(
            Approval(
                agent_job_id=job_id,
                proposed_actions=[{"tool_name": "send_test_email"}],
                action_payload_hash="legacy-hash",
                status="APPROVED",
            )
        )

    pending = client.get("/api/approvals/pending").get_json()
    assert pending["total"] == 1
    assert pending["approvals"][0]["proposed_actions"][0]["type"] == "REQUIREMENTS_REVIEW"


def test_multiple_sequential_approval_checkpoints(phase6_app):
    from app.reporting import create_approval_request_for_job
    client = phase6_app.test_client()
    c_res = client.post("/api/drives", json={"original_notice": "Seq Corp hiring 2026 batch."})
    drive_id = c_res.get_json()["drive"]["id"]
    job_id = c_res.get_json()["job"]["id"]
    sf = phase6_app.extensions["session_factory"]
    with session_scope(sf) as session:
        a1 = create_approval_request_for_job(session, drive_id, job_id, step_id="step_5")
        a2 = create_approval_request_for_job(session, drive_id, job_id, step_id="step_8")
        assert a1["approval_id"] != a2["approval_id"]
        assert a1["reused"] is False
        assert a2["reused"] is False
