import hashlib
import json
from datetime import datetime, timezone
from typing import Any
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.ai_provider import AIProvider, AIProviderError, detect_prompt_injection
from app.ai_schemas import ExecutionPlan, RecruitmentRequirements
from app.models import AgentJob, Approval, AuditLog, RecruitmentDrive, ToolExecution
from app.tools import ToolContract, build_tool_registry
from app.workflow import JobStatus, transition_job_state


class AgentExecutionError(RuntimeError):
    """Raised when agent planning or execution fails validation."""


def validate_execution_plan(
    plan: ExecutionPlan, registry: dict[str, ToolContract]
) -> None:
    seen_ids: set[str] = set()
    for step in plan.steps:
        if step.tool_name not in registry:
            raise AgentExecutionError(f"Disallowed or unknown tool: {step.tool_name}")
        for dep in step.dependencies:
            if dep not in seen_ids:
                raise AgentExecutionError(
                    f"Step {step.step_id} has invalid or forward dependency: {dep}"
                )
        seen_ids.add(step.step_id)


class PlacePilotAgent:
    def __init__(
        self,
        ai_provider: AIProvider,
        max_ai_calls: int = 3,
        max_tool_calls: int = 10,
    ):
        self.ai_provider = ai_provider
        self.max_ai_calls = max_ai_calls
        self.max_tool_calls = max_tool_calls
        self.registry = build_tool_registry()

    def _log(
        self,
        session: Session,
        job_id: int,
        event_type: str,
        action: str,
        summary: str,
        status: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        session.add(
            AuditLog(
                agent_job_id=job_id,
                event_type=event_type,
                action=action,
                decision_summary=summary,
                status=status,
                sanitized_metadata=metadata or {},
            )
        )

    def analyze_and_plan(self, session: Session, drive: RecruitmentDrive, job: AgentJob) -> dict[str, Any]:
        if job.status in {
            JobStatus.COMPLETED.value,
            JobStatus.REJECTED.value,
            JobStatus.CANCELLED.value,
        }:
            raise AgentExecutionError(f"Cannot analyze job in terminal state {job.status}.")

        ai_calls = 0
        tool_calls = 0

        if job.status in {JobStatus.QUEUED.value, JobStatus.APPROVED.value}:
            transition_job_state(job, JobStatus.RUNNING)
            drive.status = JobStatus.RUNNING.value

        injections = detect_prompt_injection(drive.original_notice)
        if injections:
            self._log(
                session,
                job.id,
                "PROMPT_INJECTION_DETECTED",
                "sanitize_untrusted_notice",
                "Potential prompt injection pattern detected in notice; isolated as untrusted data.",
                "WARNING",
                {"pattern_count": len(injections)},
            )

        # Step 1: Extract structured requirements if not already present
        if drive.extracted_requirements is None:
            if ai_calls >= self.max_ai_calls:
                raise AgentExecutionError("Maximum AI call limit reached.")
            ai_calls += 1
            try:
                requirements = self.ai_provider.extract_requirements(drive.original_notice)
            except AIProviderError as exc:
                transition_job_state(job, JobStatus.FAILED, str(exc))
                drive.status = JobStatus.FAILED.value
                self._log(session, job.id, "EXTRACTION_FAILED", "extract_requirements", str(exc), "FAILED")
                raise AgentExecutionError(str(exc)) from exc

            drive.extracted_requirements = requirements.model_dump()
            if requirements.company_name:
                drive.company_name = requirements.company_name
            if requirements.job_role:
                drive.job_role = requirements.job_role
            if requirements.application_deadline:
                drive.application_deadline = requirements.application_deadline

            self._log(
                session,
                job.id,
                "REQUIREMENTS_EXTRACTED",
                "extract_requirements",
                f"Extracted requirements for {drive.company_name or 'Unknown Company'}.",
                "SUCCESS",
                {"needs_coordinator_review": requirements.needs_coordinator_review},
            )
        else:
            requirements = RecruitmentRequirements(**drive.extracted_requirements)

        # Step 2: Generate execution plan if not already present
        if job.execution_plan is None:
            if ai_calls >= self.max_ai_calls:
                raise AgentExecutionError("Maximum AI call limit reached.")
            ai_calls += 1
            tool_descriptors = [
                {
                    "name": c.name,
                    "description": c.description,
                    "requires_approval": c.requires_approval,
                    "available": c.available,
                    "input_schema": c.input_schema.model_json_schema(),
                }
                for c in self.registry.values()
            ]
            try:
                plan = self.ai_provider.generate_plan(requirements, tool_descriptors)
                validate_execution_plan(plan, self.registry)
            except (AIProviderError, AgentExecutionError) as exc:
                transition_job_state(job, JobStatus.FAILED, str(exc))
                drive.status = JobStatus.FAILED.value
                self._log(session, job.id, "PLANNING_FAILED", "generate_plan", str(exc), "FAILED")
                raise AgentExecutionError(str(exc)) from exc

            job.execution_plan = plan.model_dump()
            self._log(
                session,
                job.id,
                "PLAN_GENERATED",
                "generate_plan",
                f"Generated {len(plan.steps)}-step execution plan.",
                "SUCCESS",
                {"step_count": len(plan.steps)},
            )
        else:
            plan = ExecutionPlan(**job.execution_plan)

        # If coordinator review is flagged, pause before executing tools
        if requirements.needs_coordinator_review:
            from app.reporting import create_approval_request_for_job
            create_approval_request_for_job(
                session,
                drive.id,
                job.id,
                proposed_actions=[
                    {
                        "type": "REQUIREMENTS_REVIEW",
                        "tool_name": "requirements_review",
                        "description": "Confirm or clarify missing/ambiguous recruitment criteria before eligibility evaluation.",
                        "missing_or_ambiguous_fields": requirements.missing_or_ambiguous_fields,
                    }
                ],
                approval_kind="REQUIREMENTS_REVIEW",
            )
            transition_job_state(job, JobStatus.PENDING_APPROVAL)
            drive.status = JobStatus.PENDING_APPROVAL.value
            self._log(
                session,
                job.id,
                "COORDINATOR_REVIEW_REQUIRED",
                "pause_for_review",
                "Ambiguous or missing eligibility criteria flagged for coordinator review.",
                "PAUSED",
                {"missing_fields": requirements.missing_or_ambiguous_fields},
            )
            session.flush()
            return {"status": job.status, "paused_reason": "COORDINATOR_REVIEW_REQUIRED"}

        # Step 3: Bounded tool execution loop
        steps = job.execution_plan["steps"]
        paused_reason: str | None = None

        while job.current_step < len(steps):
            if tool_calls >= self.max_tool_calls:
                paused_reason = "MAX_TOOL_CALLS_REACHED"
                break

            step = steps[job.current_step]
            tool_name = step["tool_name"]
            contract = self.registry.get(tool_name)
            if contract is None:
                transition_job_state(job, JobStatus.FAILED, f"Unknown tool {tool_name}")
                drive.status = JobStatus.FAILED.value
                raise AgentExecutionError(f"Unknown tool {tool_name}")

            if contract.requires_approval or step.get("requires_approval"):
                approved_rows = session.scalars(
                    select(Approval)
                    .where(Approval.agent_job_id == job.id, Approval.status == "APPROVED")
                    .order_by(Approval.id.desc())
                ).all()
                approved_record = next(
                    (
                        r
                        for r in approved_rows
                        if not any(a.get("type") == "REQUIREMENTS_REVIEW" for a in (r.proposed_actions or []))
                    ),
                    None,
                )
                if approved_record is None:
                    transition_job_state(job, JobStatus.PENDING_APPROVAL)
                    drive.status = JobStatus.PENDING_APPROVAL.value
                    paused_reason = "APPROVAL_REQUIRED"
                    self._log(
                        session,
                        job.id,
                        "APPROVAL_REQUIRED",
                        tool_name,
                        f"Paused at step {step['step_id']} requiring coordinator approval.",
                        "PAUSED",
                    )
                    break
                expected_hash = hashlib.sha256(
                    json.dumps(approved_record.proposed_actions, sort_keys=True).encode("utf-8")
                ).hexdigest()
                if expected_hash != approved_record.action_payload_hash:
                    transition_job_state(job, JobStatus.FAILED, "Approved action payload was altered.")
                    drive.status = JobStatus.FAILED.value
                    raise AgentExecutionError("Approved action payload hash mismatch.")

            if not contract.available or contract.handler is None:
                paused_reason = f"TOOL_UNAVAILABLE:{tool_name}"
                self._log(
                    session,
                    job.id,
                    "TOOL_UNAVAILABLE",
                    tool_name,
                    f"Paused at step {step['step_id']}: tool '{tool_name}' is not available in Phase 3.",
                    "PAUSED",
                )
                break

            idem_key = f"job:{job.id}:step:{step['step_id']}:{tool_name}"
            existing_exec = session.scalar(
                select(ToolExecution).where(ToolExecution.idempotency_key == idem_key)
            )
            if existing_exec and existing_exec.status == "SUCCEEDED":
                step["status"] = "COMPLETED"
                job.current_step += 1
                continue

            tool_started_at = datetime.now(timezone.utc)
            try:
                raw_args = dict(step.get("arguments") or {})
                if tool_name == "read_agent_memory":
                    raw_args.setdefault("scope", "workflow")
                    raw_args.setdefault("memory_key", f"drive_{drive.id}_state")
                elif tool_name == "write_agent_memory":
                    raw_args.setdefault("scope", "workflow")
                    raw_args.setdefault("memory_key", f"drive_{drive.id}_state")
                    raw_args.setdefault("structured_value", drive.extracted_requirements)
                elif tool_name == "request_approval":
                    raw_args["_step_id"] = step["step_id"]
                validated_in = contract.input_schema(**raw_args).model_dump()
                raw_out = contract.handler(session, drive.id, validated_in)
                validated_out = contract.output_schema(**raw_out).model_dump()
            except (ValidationError, Exception) as exc:
                transition_job_state(job, JobStatus.FAILED, f"Tool {tool_name} failed: {exc}")
                drive.status = JobStatus.FAILED.value
                session.add(
                    ToolExecution(
                        agent_job_id=job.id,
                        tool_name=tool_name,
                        validated_input=step.get("arguments") or {},
                        status="FAILED",
                        idempotency_key=idem_key,
                        error_details=str(exc),
                        completed_at=datetime.now(timezone.utc),
                    )
                )
                self._log(session, job.id, "TOOL_FAILED", tool_name, str(exc), "FAILED")
                raise AgentExecutionError(f"Tool {tool_name} failed: {exc}") from exc

            if existing_exec is None:
                session.add(
                    ToolExecution(
                        agent_job_id=job.id,
                        tool_name=tool_name,
                        validated_input=validated_in,
                        output=validated_out,
                        status="SUCCEEDED",
                        idempotency_key=idem_key,
                        started_at=tool_started_at,
                        completed_at=datetime.now(timezone.utc),
                    )
                )
            else:
                existing_exec.validated_input = validated_in
                existing_exec.output = validated_out
                existing_exec.status = "SUCCEEDED"
                existing_exec.error_details = None
                existing_exec.started_at = tool_started_at
                existing_exec.completed_at = datetime.now(timezone.utc)
            step["status"] = "COMPLETED"
            job.current_step += 1
            tool_calls += 1
            self._log(
                session,
                job.id,
                "TOOL_EXECUTED",
                tool_name,
                f"Executed {tool_name} at step {step['step_id']}.",
                "SUCCESS",
            )

            if tool_name == "request_approval":
                transition_job_state(job, JobStatus.PENDING_APPROVAL)
                drive.status = JobStatus.PENDING_APPROVAL.value
                paused_reason = "APPROVAL_REQUIRED"
                break

        if job.current_step >= len(steps) and job.status == JobStatus.RUNNING.value:
            transition_job_state(job, JobStatus.COMPLETED)
            drive.status = JobStatus.COMPLETED.value

        # Force SQLAlchemy JSON mutation detection
        job.execution_plan = {"goal": plan.goal, "steps": steps}
        session.flush()
        return {"status": job.status, "paused_reason": paused_reason}
