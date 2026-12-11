from datetime import datetime, timezone
from typing import Any
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.ai_schemas import RecruitmentRequirements
from app.models import EligibilityResult, Student


DEPARTMENT_ALIASES: dict[str, str] = {
    "cse": "CSE",
    "cs": "CSE",
    "computer science": "CSE",
    "computer science and engineering": "CSE",
    "it": "IT",
    "information technology": "IT",
    "ai&ds": "AI&DS",
    "aids": "AI&DS",
    "ai & ds": "AI&DS",
    "artificial intelligence and data science": "AI&DS",
    "ai": "AI&DS",
    "ece": "ECE",
    "electronics and communication": "ECE",
    "electronics and communication engineering": "ECE",
    "eee": "EEE",
    "electrical and electronics": "EEE",
    "electrical and electronics engineering": "EEE",
    "mech": "MECH",
    "mechanical": "MECH",
    "mechanical engineering": "MECH",
    "civil": "CIVIL",
    "civil engineering": "CIVIL",
}


def normalize_department(dept: str | None) -> str | None:
    if not dept:
        return None
    cleaned = " ".join(dept.strip().lower().split())
    return DEPARTMENT_ALIASES.get(cleaned, dept.strip().upper())


def evaluate_student_against_requirements(
    student: Student,
    requirements: RecruitmentRequirements,
) -> dict[str, Any]:
    passed: list[str] = []
    failed: list[str] = []
    missing: list[str] = []
    explanations: list[str] = []

    # 1. CGPA
    if requirements.minimum_cgpa is not None:
        if student.cgpa is None:
            missing.append("cgpa")
            explanations.append("Student CGPA is missing.")
        elif student.cgpa >= requirements.minimum_cgpa:
            passed.append("minimum_cgpa")
            explanations.append(
                f"CGPA {student.cgpa:.2f} meets minimum {requirements.minimum_cgpa:.2f}."
            )
        else:
            failed.append("minimum_cgpa")
            explanations.append(
                f"CGPA {student.cgpa:.2f} is below minimum {requirements.minimum_cgpa:.2f}."
            )

    # 2. Active backlogs
    if requirements.maximum_active_backlogs is not None:
        if student.active_backlogs is None:
            missing.append("active_backlogs")
            explanations.append("Student active backlog count is missing.")
        elif student.active_backlogs <= requirements.maximum_active_backlogs:
            passed.append("maximum_active_backlogs")
            explanations.append(
                f"Active backlogs ({student.active_backlogs}) within limit ({requirements.maximum_active_backlogs})."
            )
        else:
            failed.append("maximum_active_backlogs")
            explanations.append(
                f"Active backlogs ({student.active_backlogs}) exceed limit ({requirements.maximum_active_backlogs})."
            )

    # 3. Department
    if requirements.eligible_departments:
        norm_allowed = {
            normalize_department(d) for d in requirements.eligible_departments if d
        }
        norm_student_dept = normalize_department(student.department)
        if not norm_student_dept:
            missing.append("department")
            explanations.append("Student department is missing.")
        elif norm_student_dept in norm_allowed:
            passed.append("eligible_departments")
            explanations.append(f"Department {norm_student_dept} is eligible.")
        else:
            failed.append("eligible_departments")
            explanations.append(
                f"Department {norm_student_dept} is not in eligible departments {sorted(norm_allowed)}."
            )

    # 4. Graduation year
    if requirements.allowed_graduation_years:
        if student.graduation_year is None:
            missing.append("graduation_year")
            explanations.append("Student graduation year is missing.")
        elif student.graduation_year in requirements.allowed_graduation_years:
            passed.append("allowed_graduation_years")
            explanations.append(
                f"Graduation year {student.graduation_year} matches allowed years."
            )
        else:
            failed.append("allowed_graduation_years")
            explanations.append(
                f"Graduation year {student.graduation_year} does not match {requirements.allowed_graduation_years}."
            )

    # 5. Mandatory required skills (case-insensitive)
    if requirements.required_skills:
        student_skills = {s.strip().lower() for s in (student.skills or []) if s and s.strip()}
        if not student_skills:
            missing.append("skills")
            explanations.append("Student skills are missing for required skill check.")
        else:
            missing_skills = [
                req for req in requirements.required_skills
                if req.strip().lower() not in student_skills
            ]
            if not missing_skills:
                passed.append("required_skills")
                explanations.append("All required skills matched.")
            else:
                failed.append("required_skills")
                explanations.append(
                    f"Missing required skills: {', '.join(missing_skills)}."
                )

    if failed:
        status = "INELIGIBLE"
    elif missing or requirements.needs_coordinator_review:
        status = "NEEDS_REVIEW"
    else:
        status = "ELIGIBLE"

    return {
        "student_id": student.id,
        "eligibility_status": status,
        "passed_criteria": passed,
        "failed_criteria": failed,
        "missing_information": missing,
        "explanations": explanations,
    }


def evaluate_drive_eligibility(
    session: Session,
    drive_id: int,
    requirements: RecruitmentRequirements,
) -> dict[str, Any]:
    students = session.scalars(select(Student).order_by(Student.id.asc())).all()
    existing_map = {
        er.student_id: er
        for er in session.scalars(
            select(EligibilityResult).where(EligibilityResult.recruitment_drive_id == drive_id)
        ).all()
    }

    now = datetime.now(timezone.utc)
    results: list[dict[str, Any]] = []
    dept_breakdown: dict[str, dict[str, int]] = {}
    criteria_failures: dict[str, int] = {}

    eligible_count = 0
    ineligible_count = 0
    needs_review_count = 0

    for student in students:
        outcome = evaluate_student_against_requirements(student, requirements)
        status = outcome["eligibility_status"]
        if status == "ELIGIBLE":
            eligible_count += 1
        elif status == "INELIGIBLE":
            ineligible_count += 1
        else:
            needs_review_count += 1

        dept = normalize_department(student.department) or "UNKNOWN"
        if dept not in dept_breakdown:
            dept_breakdown[dept] = {"ELIGIBLE": 0, "INELIGIBLE": 0, "NEEDS_REVIEW": 0}
        dept_breakdown[dept][status] += 1

        for fc in outcome["failed_criteria"]:
            criteria_failures[fc] = criteria_failures.get(fc, 0) + 1

        stored_payload = {
            "passed_criteria": outcome["passed_criteria"],
            "failed_criteria": outcome["failed_criteria"],
            "missing_information": outcome["missing_information"],
            "explanations": outcome["explanations"],
        }

        existing = existing_map.get(student.id)
        if existing is None:
            session.add(
                EligibilityResult(
                    recruitment_drive_id=drive_id,
                    student_id=student.id,
                    eligibility_status=status,
                    reasons=stored_payload,
                    evaluated_at=now,
                )
            )
        else:
            existing.eligibility_status = status
            existing.reasons = stored_payload
            existing.evaluated_at = now

        results.append(outcome)

    session.flush()
    total = len(students)
    pct = round((eligible_count / total) * 100.0, 2) if total > 0 else 0.0

    return {
        "total_evaluated": total,
        "eligible_count": eligible_count,
        "ineligible_count": ineligible_count,
        "needs_review_count": needs_review_count,
        "eligibility_percentage": pct,
        "department_breakdown": dept_breakdown,
        "criteria_failure_counts": criteria_failures,
        "results": results,
    }
