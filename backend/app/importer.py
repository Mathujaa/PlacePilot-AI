import csv
from pathlib import Path
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import Student


class StudentRecordSchema(BaseModel):
    registration_number: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    synthetic_email: str = Field(min_length=3, max_length=160)
    department: str = Field(min_length=1, max_length=64)
    cgpa: float = Field(ge=0.0, le=10.0)
    graduation_year: int = Field(ge=2000, le=2100)
    active_backlogs: int = Field(ge=0)
    skills: list[str] = Field(default_factory=list)


class ImportSummary(BaseModel):
    imported: int
    skipped_duplicates: int
    errors: list[str] = Field(default_factory=list)


def import_students_from_csv(session: Session, csv_path: str | Path) -> ImportSummary:
    path = Path(csv_path)
    if not path.exists():
        raise FileNotFoundError(f"Student CSV not found at {path}")

    existing_regs = set(
        session.scalars(select(Student.registration_number)).all()
    )
    seen_in_file: set[str] = set()
    imported = 0
    skipped = 0
    errors: list[str] = []

    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for idx, row in enumerate(reader, start=2):
            reg = (row.get("student_id") or "").strip()
            if reg in existing_regs or reg in seen_in_file:
                skipped += 1
                continue

            raw_skills = (row.get("skills") or "").strip()
            skills = [s.strip() for s in raw_skills.split(",") if s.strip()]

            try:
                validated = StudentRecordSchema(
                    registration_number=reg,
                    name=(row.get("name") or "").strip(),
                    synthetic_email=(row.get("email") or "").strip(),
                    department=(row.get("department") or "").strip(),
                    cgpa=float(row.get("cgpa")),
                    graduation_year=int(row.get("graduation_year")),
                    active_backlogs=int(row.get("active_backlogs")),
                    skills=skills,
                )
            except (ValidationError, TypeError, ValueError) as exc:
                errors.append(f"Row {idx}: {exc}")
                continue

            student = Student(
                registration_number=validated.registration_number,
                name=validated.name,
                synthetic_email=validated.synthetic_email,
                department=validated.department,
                cgpa=validated.cgpa,
                graduation_year=validated.graduation_year,
                active_backlogs=validated.active_backlogs,
                skills=validated.skills,
            )
            session.add(student)
            seen_in_file.add(validated.registration_number)
            imported += 1

    session.flush()
    return ImportSummary(
        imported=imported,
        skipped_duplicates=skipped,
        errors=errors,
    )
