from typing import Any
from pydantic import BaseModel, Field


class RecruitmentRequirements(BaseModel):
    company_name: str | None = Field(default=None)
    job_role: str | None = Field(default=None)
    eligible_departments: list[str] = Field(default_factory=list)
    minimum_cgpa: float | None = Field(default=None, ge=0.0, le=10.0)
    allowed_graduation_years: list[int] = Field(default_factory=list)
    maximum_active_backlogs: int | None = Field(default=None, ge=0)
    required_skills: list[str] = Field(default_factory=list)
    application_deadline: str | None = Field(default=None)
    recruitment_datetime: str | None = Field(default=None)
    venue_or_meeting_details: str | None = Field(default=None)
    application_instructions: str | None = Field(default=None)
    missing_or_ambiguous_fields: list[str] = Field(default_factory=list)
    supporting_excerpts: list[str] = Field(default_factory=list)
    needs_coordinator_review: bool = Field(default=False)


class PlanStep(BaseModel):
    step_id: str = Field(min_length=1, max_length=64)
    tool_name: str = Field(min_length=1, max_length=100)
    purpose: str = Field(min_length=1, max_length=500)
    arguments: dict[str, Any] = Field(default_factory=dict)
    dependencies: list[str] = Field(default_factory=list)
    requires_approval: bool = Field(default=False)
    status: str = Field(default="PENDING")


class ExecutionPlan(BaseModel):
    goal: str = Field(min_length=1, max_length=500)
    steps: list[PlanStep] = Field(min_length=1, max_length=15)
