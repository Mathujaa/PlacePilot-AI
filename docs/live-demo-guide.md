# PlacePilot AI — Live Demo & Viva Guide

## Startup Commands
1. Backend: `cd backend && .\.venv\Scripts\python.exe run.py`
2. Worker: `cd backend && .\.venv\Scripts\python.exe worker.py`
3. Frontend: `cd frontend && npm run dev`

## Likely Judge Questions & Answers
- **How does this differ from a chatbot?** It uses a bounded agent loop (`PlacePilotAgent`), persistent SQLite job queue, atomic worker claiming, and deterministic tools rather than single-turn chat.
- **How do you prevent prompt injection?** Uploaded notices are isolated in `<UNTRUSTED_NOTICE>` tags, scanned for injection patterns, and constrained by an explicit 11-tool allowlist and Pydantic schemas.
- **How is human approval enforced?** External tools (`export_recruitment_sheet`, `create_calendar_event`, `send_test_email`) are blocked in code until an `Approval` record with matching `action_payload_hash` is authorized via `X-Coordinator-Token`.
- **How do you prevent duplicate execution?** Notice SHA-256 hashing (`409 Conflict`), job `idempotency_key`, `ToolExecution` idempotency keys, and `Artifact` reuse.
