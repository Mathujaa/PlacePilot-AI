# PlacePilot AI — Hackathon Write-Up

**Event:** Vlinder Beyond the Chat Box – AI Agent Hackathon  
**Track:** Track 1 – Autopilot  

## 1. Problem & Solution
Campus placement teams spend hours manually parsing recruitment notices, filtering student spreadsheets, drafting emails, and scheduling assessments. **PlacePilot AI** converts unstructured PDF/TXT notices into an autonomous, auditable placement workflow with human-in-the-loop approval.

## 2. System Design (Agent Loop, Planning, Tools, Memory)
- **Structured Extraction & Planning:** Gemini (`gemini-3.5-flash-lite`) extracts `RecruitmentRequirements` and generates a validated `ExecutionPlan` constrained to an explicit 11-tool allowlist.
- **Deterministic Eligibility:** `evaluate_eligibility` evaluates all 32 synthetic students in SQLite using objective rules (CGPA, backlogs, normalized department aliases, graduation year, case-insensitive skills).
- **Persistent Memory & Background Worker:** `backend/worker.py` atomically claims `QUEUED` and `APPROVED` jobs, recovers expired leases, and retries transient errors with exponential backoff.

## 3. Safety & Control
- **Untrusted Input Isolation:** Notices are wrapped in `<UNTRUSTED_NOTICE>` tags with prompt-injection detection.
- **Human Approval Gate:** External actions (`export_recruitment_sheet`, `create_calendar_event`, `send_test_email`) are blocked until a coordinator approves with `X-Coordinator-Token` and an immutable SHA-256 `action_payload_hash`.
- **No Fake Successes:** Unconfigured SMTP generates `.eml` drafts (`DRAFT_CREATED`); calendar generation produces importable `.ics` files.

## 4. Proof That It Works
- **30/30** backend `pytest` tests and **4/4** frontend `vitest` tests pass.
- **Live Gemini API** verified with `gemini-3.5-flash-lite` for structured extraction and 11-step plan generation.
- **Docker Compose** (`backend`, `worker`, `frontend`) configured for reproducible deployment.
