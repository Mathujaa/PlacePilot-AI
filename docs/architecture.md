# PlacePilot AI — System Architecture

## 1. High-Level Overview

PlacePilot AI is an autonomous campus recruitment workflow agent that converts unstructured company recruitment notices (PDF or text) into executable placement workflows with human-in-the-loop safety controls.

- **Frontend:** React + Vite + Tailwind CSS (Coordinator Dashboard, Upload & Review UI, Approval Queue, Audit Logs)
- **Backend:** Python Flask REST API + SQLite (SQLAlchemy)
- **AI Engine:** Google Gemini API (`google-genai` SDK) with structured JSON schema outputs
- **Document & Data Processing:** PyMuPDF (`fitz`) for PDF text extraction, Pandas & OpenPyXL for student CSV/Excel processing
- **Background Execution:** Persistent SQLite-backed job queue processed by a dedicated Python worker

---

## 2. Agent Execution Loop

1. **Ingest:** Coordinator uploads a recruitment notice (`.pdf` or `.txt`). Raw text is extracted and treated as untrusted input.
2. **Extract & Validate:** Gemini extracts structured recruitment criteria (company, role, min CGPA, eligible departments, graduation year, max backlogs, deadlines, rounds) validated against a Pydantic schema.
3. **Plan:** The agent generates a deterministic, step-by-step execution plan and selects tools from the explicit allowlist.
4. **Evaluate Eligibility:** The eligibility tool filters the synthetic student dataset (`data/students.csv`) using objective criteria and produces per-student explanations (eligible vs. ineligible + reasons).
5. **Prepare Actions:** The agent drafts personalized notifications, calendar event payloads, and recruitment spreadsheet updates.
6. **Human Approval Gate:** All external actions are queued in `PENDING_APPROVAL` state. Nothing external executes without explicit coordinator approval.
7. **Execute & Record:** Approved jobs are executed by the background worker with idempotency keys. Results, failures, and time savings are recorded in structured audit logs.

---

## 3. Tool Registry (Explicit Allowlist)

| Tool Name | Purpose | Side Effects | Approval Required |
|---|---|---|---|
| `extract_notice_text` | Extract text from PDF/TXT notice | Read-only | No |
| `parse_recruitment_criteria` | Structure notice into Pydantic schema via Gemini | Read-only | No |
| `evaluate_student_eligibility` | Filter students CSV with objective rules + explanations | Read-only | No |
| `draft_notifications` | Prepare personalized email/message drafts | DB write (draft) | No |
| `send_test_email` | Send/log test notification | External / Simulated | **Yes** |
| `create_calendar_event` | Generate `.ics` / calendar event | External / Simulated | **Yes** |
| `export_recruitment_sheet` | Update/export Excel workbook via OpenPyXL | File write | **Yes** |

---

## 4. Database Design (SQLite + SQLAlchemy)

SQLite is configured with `PRAGMA foreign_keys=ON` and `PRAGMA journal_mode=WAL` in `backend/app/db.py`.

- **`students`**: Synthetic student records (`registration_number` unique, `cgpa` in `[0, 10]`, `active_backlogs >= 0`, `skills` JSON).
- **`recruitment_drives`**: Uploaded recruitment notices, `notice_content_hash` (unique SHA-256 for duplicate prevention), extracted JSON criteria, and status.
- **`agent_jobs`**: Persistent workflow jobs (`QUEUED`, `RUNNING`, `PENDING_APPROVAL`, `APPROVED`, `REJECTED`, `COMPLETED`, `FAILED`, `CANCELLED`), `current_step`, `idempotency_key` (unique), `attempt_count`, `max_retries`.
- **`eligibility_results`**: Per-student evaluation outcome (`eligibility_status`, `reasons` JSON) with unique `(recruitment_drive_id, student_id)` constraint.
- **`approvals`**: Human-in-the-loop approval requests (`proposed_actions`, `action_payload_hash`, `status`, `approver_id`, `decision_at`, `reason`).
- **`tool_executions`**: Tool call records with `idempotency_key` (unique), `validated_input`, `output`, `status`, and `error_details`.
- **`audit_logs`**: Immutable structured log of every agent step, tool call, approval decision, and execution outcome (no secrets/credentials).
- **`agent_memory`**: Persistent key-value memory scoped by `(recruitment_drive_id, scope, memory_key)`.

### Workflow State Transitions (`backend/app/workflow.py`)
- `QUEUED` -> `RUNNING`, `CANCELLED`, `FAILED`
- `RUNNING` -> `PENDING_APPROVAL`, `COMPLETED`, `FAILED`, `CANCELLED`
- `PENDING_APPROVAL` -> `APPROVED`, `REJECTED`, `CANCELLED`
- `APPROVED` -> `RUNNING`, `FAILED`, `CANCELLED`
- `FAILED` -> `QUEUED` (retry)
- `REJECTED`, `COMPLETED`, `CANCELLED` -> terminal states (no further transitions)

### Phase 2 REST API Endpoints (`backend/app/routes.py`)
- `GET /api/health`
- `GET /api/students`
- `GET /api/drives`, `GET /api/drives/<id>`, `POST /api/drives`
- `GET /api/jobs`, `GET /api/jobs/<id>`, `GET /api/jobs/<id>/logs`, `GET /api/jobs/<id>/approvals`
- `GET /api/dashboard/stats`

---

## 5. Background Processing

- A lightweight Python worker polls the `jobs` table in SQLite using atomic status transitions (`PENDING` -> `RUNNING`).
- Each job carries an `idempotency_key` (e.g., hash of `workflow_id + action_type + target`) so retries or duplicate triggers never execute the same external action twice.

---

## 6. Safety Controls & Approval Flow

- **Untrusted Input Isolation:** Uploaded PDF/TXT content is sanitized and passed inside delimited data blocks to Gemini; prompt-injection attempts cannot alter the tool allowlist.
- **Schema Validation:** All LLM outputs are validated with Pydantic before entering the workflow state.
- **Human-in-the-Loop:** External actions (`send_test_email`, `create_calendar_event`, `export_recruitment_sheet`) are strictly blocked until a coordinator explicitly approves them.
- **No Fake Successes:** Simulated or dry-run executions are explicitly labeled as `SIMULATED` in logs and UI.
- **Synthetic Data & Secrets:** Only synthetic student data is used; API keys are loaded strictly from environment variables (`.env`).
