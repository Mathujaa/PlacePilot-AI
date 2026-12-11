from pydantic import BaseModel, Field


class CreateDriveRequest(BaseModel):
    original_notice: str = Field(min_length=10, max_length=50000)
    company_name: str | None = Field(default=None, max_length=160)
    job_role: str | None = Field(default=None, max_length=160)
    application_deadline: str | None = Field(default=None, max_length=64)
