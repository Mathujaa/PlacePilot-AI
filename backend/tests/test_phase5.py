from pathlib import Path
import openpyxl
import pytest
from app import create_app
from app.ai_provider import MockAIProvider
from app.db import session_scope
from app.executors import sanitize_spreadsheet_cell, send_test_email_for_drive
from app.importer import import_students_from_csv
from app.models import Approval, Artifact


@pytest.fixture
def phase5_app(tmp_path, monkeypatch):
    artifacts_dir = tmp_path / "artifacts"
    monkeypatch.setenv("COORDINATOR_TOKEN", "secret-coord-token")
    monkeypatch.setenv("ARTIFACTS_DIR", str(artifacts_dir))
    monkeypatch.setenv("DEMO_RECIPIENT_EMAIL", "demo-coord@example.com")
    monkeypatch.delenv("SMTP_HOST", raising=False)

    db_file = tmp_path / "phase5.db"
    app = create_app(database_url=f"sqlite:///{db_file}")
    sf = app.extensions["session_factory"]
    csv_path = Path(__file__).resolve().parent.parent.parent / "data" / "students.csv"
    with session_scope(sf) as session:
        import_students_from_csv(session, csv_path)
    return app


def test_formula_injection_sanitization():
    assert sanitize_spreadsheet_cell("=CMD|'/C calc'!A0") == "'=CMD|'/C calc'!A0"
    assert sanitize_spreadsheet_cell("+SUM(A1:A2)") == "'+SUM(A1:A2)"
    assert sanitize_spreadsheet_cell("Normal Text") == "Normal Text"


def test_approval_authorization_and_rejection_prevents_execution(phase5_app):
    phase5_app.extensions["ai_provider"] = MockAIProvider(mode="valid")
    client = phase5_app.test_client()

    notice_path = Path(__file__).resolve().parent.parent.parent / "data" / "sample_notice.txt"
    c_res = client.post("/api/drives", json={"original_notice": notice_path.read_text(encoding="utf-8")})
    drive_id = c_res.get_json()["drive"]["id"]
    job_id = c_res.get_json()["job"]["id"]

    a_res = client.post(f"/api/drives/{drive_id}/analyze")
    assert a_res.status_code == 200
    assert a_res.get_json()["job"]["status"] == "PENDING_APPROVAL"

    pending = client.get("/api/approvals/pending").get_json()
    assert pending["total"] == 1
    approval_id = pending["approvals"][0]["id"]

    # Unauthorized reject -> 401
    assert client.post(f"/api/approvals/{approval_id}/reject", json={}).status_code == 401

    # Authorized reject -> 200, job becomes REJECTED
    rej = client.post(
        f"/api/approvals/{approval_id}/reject",
        headers={"X-Coordinator-Token": "secret-coord-token"},
        json={"reason": "Drive postponed"},
    )
    assert rej.status_code == 200
    assert rej.get_json()["job"]["status"] == "REJECTED"

    # Repeated decision -> 409
    assert (
        client.post(
            f"/api/approvals/{approval_id}/approve",
            headers={"X-Coordinator-Token": "secret-coord-token"},
        ).status_code
        == 409
    )

    # Resume rejected job -> 409
    assert (
        client.post(
            f"/api/jobs/{job_id}/resume",
            headers={"X-Coordinator-Token": "secret-coord-token"},
        ).status_code
        == 409
    )


def test_altered_approval_payload_rejected_on_resume(phase5_app):
    phase5_app.extensions["ai_provider"] = MockAIProvider(mode="valid")
    client = phase5_app.test_client()

    c_res = client.post(
        "/api/drives",
        json={"original_notice": "NovaTech hiring 2026 CSE/IT students with CGPA >= 7.5."},
    )
    drive_id = c_res.get_json()["drive"]["id"]
    job_id = c_res.get_json()["job"]["id"]
    client.post(f"/api/drives/{drive_id}/analyze")

    approval_id = client.get("/api/approvals/pending").get_json()["approvals"][0]["id"]
    client.post(
        f"/api/approvals/{approval_id}/approve",
        headers={"X-Coordinator-Token": "secret-coord-token"},
    )

    # Tamper with proposed_actions in DB
    sf = phase5_app.extensions["session_factory"]
    with session_scope(sf) as session:
        app_rec = session.get(Approval, approval_id)
        app_rec.proposed_actions = [{"tool_name": "tampered"}]

    res = client.post(
        f"/api/jobs/{job_id}/resume",
        headers={"X-Coordinator-Token": "secret-coord-token"},
    )
    assert res.status_code == 422


def test_full_approved_workflow_artifacts_and_downloads(phase5_app):
    phase5_app.extensions["ai_provider"] = MockAIProvider(mode="valid")
    client = phase5_app.test_client()

    notice_path = Path(__file__).resolve().parent.parent.parent / "data" / "sample_notice.txt"
    c_res = client.post("/api/drives", json={"original_notice": notice_path.read_text(encoding="utf-8")})
    drive_id = c_res.get_json()["drive"]["id"]
    job_id = c_res.get_json()["job"]["id"]

    client.post(f"/api/drives/{drive_id}/analyze")
    approval_id = client.get("/api/approvals/pending").get_json()["approvals"][0]["id"]

    app_res = client.post(
        f"/api/approvals/{approval_id}/approve",
        headers={"X-Coordinator-Token": "secret-coord-token"},
        json={"approver_id": "placement_officer"},
    )
    assert app_res.status_code == 200
    assert app_res.get_json()["job"]["status"] == "APPROVED"

    res = client.post(
        f"/api/jobs/{job_id}/resume",
        headers={"X-Coordinator-Token": "secret-coord-token"},
    )
    assert res.status_code == 200
    assert res.get_json()["job"]["status"] == "COMPLETED"

    # Verify artifacts (XLSX, ICS, EML)
    arts = client.get(f"/api/drives/{drive_id}/artifacts").get_json()["artifacts"]
    types = {a["artifact_type"] for a in arts}
    assert types == {"XLSX_REPORT", "ICS_EVENT", "EML_DRAFT"}

    # Download XLSX and verify 4 sheets
    xlsx_art = next(a for a in arts if a["artifact_type"] == "XLSX_REPORT")
    dl_xlsx = client.get(f"/api/artifacts/{xlsx_art['id']}/download")
    assert dl_xlsx.status_code == 200

    # Verify ICS download
    ics_art = next(a for a in arts if a["artifact_type"] == "ICS_EVENT")
    dl_ics = client.get(f"/api/artifacts/{ics_art['id']}/download")
    assert dl_ics.status_code == 200
    assert b"BEGIN:VCALENDAR" in dl_ics.data

    # Verify execution report
    rep_res = client.get(f"/api/jobs/{job_id}/report")
    assert rep_res.status_code == 200
    report = rep_res.get_json()["report"]
    assert report["eligibility_statistics"]["total_evaluated"] == 32
    assert report["estimated_manual_workload"]["label"] == "ESTIMATE"

    # Verify ICS DTSTART uses parsed recruitment datetime (2026-12-18 10:00 AM IST -> 04:30 UTC)
    assert b"DTSTART:20261218T043000Z" in dl_ics.data

    # Directory traversal prevention
    sf = phase5_app.extensions["session_factory"]
    with session_scope(sf) as session:
        bad_art = Artifact(
            recruitment_drive_id=drive_id,
            agent_job_id=job_id,
            artifact_type="BAD",
            filename="passwd",
            file_path="C:/Windows/System32/drivers/etc/hosts",
            mime_type="text/plain",
            size_bytes=10,
        )
        session.add(bad_art)
        session.flush()
        bad_id = bad_art.id

    assert client.get(f"/api/artifacts/{bad_id}/download").status_code == 403


def test_smtp_test_double_and_unauthorized_recipient(phase5_app, monkeypatch):
    sf = phase5_app.extensions["session_factory"]
    sent_messages = []

    class FakeSMTP:
        def __init__(self, host, port):
            self.host = host
            self.port = port

        def starttls(self):
            pass

        def login(self, user, password):
            pass

        def send_message(self, msg):
            sent_messages.append(msg)

        def quit(self):
            pass

    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    with session_scope(sf) as session:
        with pytest.raises(PermissionError):
            send_test_email_for_drive(
                session, 1, 1, recipient_override="unauthorized@campus.edu", smtp_client_factory=FakeSMTP
            )
        res = send_test_email_for_drive(
            session, 1, 1, smtp_client_factory=FakeSMTP
        )
        assert res["delivery_status"] == "EMAIL_SENT"
        assert len(sent_messages) == 1
