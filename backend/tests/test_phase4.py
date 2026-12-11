from pathlib import Path
import pytest
from app import create_app
from app.ai_provider import MockAIProvider
from app.ai_schemas import RecruitmentRequirements
from app.db import session_scope
from app.eligibility import evaluate_drive_eligibility, evaluate_student_against_requirements
from app.importer import import_students_from_csv
from app.models import RecruitmentDrive, Student
from app.preparers import prepare_calendar_event_for_drive, prepare_notifications_for_drive


@pytest.fixture
def phase4_app(tmp_path):
    db_file = tmp_path / "phase4.db"
    app = create_app(database_url=f"sqlite:///{db_file}")
    sf = app.extensions["session_factory"]
    csv_path = Path(__file__).resolve().parent.parent.parent / "data" / "students.csv"
    with session_scope(sf) as session:
        import_students_from_csv(session, csv_path)
    return app


def _make_student(**kwargs) -> Student:
    defaults = {
        "id": 1,
        "registration_number": "STU001",
        "name": "Test Student",
        "synthetic_email": "test@campus.edu",
        "department": "CSE",
        "cgpa": 8.0,
        "graduation_year": 2026,
        "active_backlogs": 0,
        "skills": ["Python", "React"],
    }
    defaults.update(kwargs)
    return Student(**defaults)


def test_eligibility_rules_edge_cases():
    base_req = RecruitmentRequirements(
        eligible_departments=["Computer Science and Engineering", "IT"],
        minimum_cgpa=7.5,
        allowed_graduation_years=[2026],
        maximum_active_backlogs=0,
        required_skills=["python", "REACT"],
    )

    # Exact CGPA threshold & case-insensitive skills & department alias
    s_exact = _make_student(cgpa=7.5, department="cse", skills=["Python", "react"])
    res_exact = evaluate_student_against_requirements(s_exact, base_req)
    assert res_exact["eligibility_status"] == "ELIGIBLE"

    # Insufficient CGPA
    s_low_cgpa = _make_student(cgpa=7.49)
    assert evaluate_student_against_requirements(s_low_cgpa, base_req)["eligibility_status"] == "INELIGIBLE"

    # Department mismatch
    s_dept = _make_student(department="MECH")
    assert evaluate_student_against_requirements(s_dept, base_req)["eligibility_status"] == "INELIGIBLE"

    # Graduation year mismatch
    s_year = _make_student(graduation_year=2027)
    assert evaluate_student_against_requirements(s_year, base_req)["eligibility_status"] == "INELIGIBLE"

    # Excessive backlogs
    s_backlogs = _make_student(active_backlogs=1)
    assert evaluate_student_against_requirements(s_backlogs, base_req)["eligibility_status"] == "INELIGIBLE"

    # Missing required skills
    s_no_skill = _make_student(skills=["Java"])
    assert evaluate_student_against_requirements(s_no_skill, base_req)["eligibility_status"] == "INELIGIBLE"

    # Unspecified criteria do not disqualify
    open_req = RecruitmentRequirements()
    assert evaluate_student_against_requirements(s_low_cgpa, open_req)["eligibility_status"] == "ELIGIBLE"

    # Missing student skills -> NEEDS_REVIEW
    s_missing_skills = _make_student(skills=[])
    res_review = evaluate_student_against_requirements(s_missing_skills, base_req)
    assert res_review["eligibility_status"] == "NEEDS_REVIEW"
    assert "skills" in res_review["missing_information"]


def test_drive_eligibility_summary_and_duplicate_prevention(phase4_app):
    sf = phase4_app.extensions["session_factory"]
    reqs = RecruitmentRequirements(
        company_name="NovaTech",
        job_role="SDE-1",
        eligible_departments=["CSE", "IT", "AI&DS", "ECE"],
        minimum_cgpa=7.5,
        allowed_graduation_years=[2026],
        maximum_active_backlogs=0,
    )
    with session_scope(sf) as session:
        drive = RecruitmentDrive(
            company_name="NovaTech",
            job_role="SDE-1",
            original_notice="NovaTech hiring 2026 batch.",
            notice_content_hash="hash-novatech-p4",
            extracted_requirements=reqs.model_dump(),
            status="QUEUED",
        )
        session.add(drive)
        session.flush()

        s1 = evaluate_drive_eligibility(session, drive.id, reqs)
        s2 = evaluate_drive_eligibility(session, drive.id, reqs)
        assert s1["total_evaluated"] == 32
        assert s1["eligible_count"] + s1["ineligible_count"] + s1["needs_review_count"] == 32
        assert s2["eligible_count"] == s1["eligible_count"]


def test_calendar_missing_recruitment_date_fallback(phase4_app):
    sf = phase4_app.extensions["session_factory"]
    reqs = RecruitmentRequirements(
        company_name="DeadlineOnly Corp",
        job_role="Analyst",
        application_deadline="2026-12-20 17:00 IST",
        recruitment_datetime=None,
    )
    with session_scope(sf) as session:
        drive = RecruitmentDrive(
            company_name="DeadlineOnly Corp",
            job_role="Analyst",
            original_notice="Apply by 2026-12-20 17:00 IST.",
            notice_content_hash="hash-deadline-only",
            extracted_requirements=reqs.model_dump(),
            status="QUEUED",
        )
        session.add(drive)
        session.flush()

        preview = prepare_calendar_event_for_drive(session, drive.id)
        assert preview["prepared"] is True
        assert preview["event_type"] == "DEADLINE_REMINDER"
        assert preview["timezone"] == "Asia/Kolkata"


def test_end_to_end_phase4_agent_and_endpoints(phase4_app):
    phase4_app.extensions["ai_provider"] = MockAIProvider(mode="valid")
    client = phase4_app.test_client()

    notice_path = Path(__file__).resolve().parent.parent.parent / "data" / "sample_notice.txt"
    create_res = client.post(
        "/api/drives",
        json={"original_notice": notice_path.read_text(encoding="utf-8")},
    )
    assert create_res.status_code == 201
    drive_id = create_res.get_json()["drive"]["id"]

    analyze_res = client.post(f"/api/drives/{drive_id}/analyze")
    assert analyze_res.status_code == 200
    assert analyze_res.get_json()["job"]["status"] == "PENDING_APPROVAL"
    assert analyze_res.get_json()["result"]["paused_reason"] == "APPROVAL_REQUIRED"

    # Eligibility endpoints + filtering
    elig_all = client.get(f"/api/drives/{drive_id}/eligibility").get_json()
    assert elig_all["total"] == 32

    elig_cse = client.get(
        f"/api/drives/{drive_id}/eligibility?status=ELIGIBLE&department=CSE"
    ).get_json()
    assert all(r["eligibility_status"] == "ELIGIBLE" and r["department"] == "CSE" for r in elig_cse["results"])

    summary = client.get(f"/api/drives/{drive_id}/eligibility/summary").get_json()
    assert summary["total_evaluated"] == 32
    assert summary["eligible_count"] > 0

    notifs = client.get(f"/api/drives/{drive_id}/notifications").get_json()
    assert notifs["total_drafts"] == summary["eligible_count"]
    assert all(d["status"] == "DRAFT" for d in notifs["drafts"])

    cal = client.get(f"/api/drives/{drive_id}/calendar-preview").get_json()
    assert cal["prepared"] is True
    assert cal["event_type"] == "RECRUITMENT_EVENT"
    assert cal["timezone"] == "Asia/Kolkata"
