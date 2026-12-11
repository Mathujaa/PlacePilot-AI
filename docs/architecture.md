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

- **`notices`**: Uploaded recruitment notices, raw text, content hash (for duplicate detection), extracted JSON criteria.
- **`workflows`**: Agent execution plans, current state (`PLANNED`, `AWAITING_APPROVAL`, `RUNNING`, `COMPLETED`, `FAILED`).
- **`eligibility_results`**: Per-student evaluation outcome (`eligible` boolean, explanation string) linked to `workflow_id`.
- **`approval_requests`**: Pending/approved/rejected external actions with payload, idempotency key, and coordinator decision timestamp.
- **`jobs`**: Persistent SQLite-backed job queue (`PENDING`, `RUNNING`, `SUCCEEDED`, `FAILED`, `RETRYING`) with `idempotency_key` and `attempts`.
- **`audit_logs`**: Immutable structured log of every agent step, tool call, approval decision, and execution outcome.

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
