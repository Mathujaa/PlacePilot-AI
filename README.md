# PlacePilot AI

**Vlinder "Beyond the Chat Box – AI Agent Hackathon" | Track 1 – Autopilot**

PlacePilot AI is an autonomous campus recruitment workflow agent that converts unstructured company recruitment notices (PDF or text) into executable placement workflows with human-in-the-loop safety controls, persistent memory, and a dedicated background worker.

---

## Demo Video

Watch PlacePilot AI in action, demonstrating recruitment notice processing, dynamic AI planning, student eligibility evaluation, human approval, autonomous background execution, artifact generation, and audit logging.

[![Watch Demo Video](https://img.shields.io/badge/Watch-Demo%20Video-4285F4?style=for-the-badge&logo=googledrive&logoColor=white)](https://drive.google.com/file/d/1JsMZqV27VbNHOpCVC9V1BWOGFKUgu8uz/view?usp=sharing)

**[Click here to watch the complete demo video](https://drive.google.com/file/d/1JsMZqV27VbNHOpCVC9V1BWOGFKUgu8uz/view?usp=sharing)**

---

## Problem Statement
Campus placement coordinators manually read unstructured recruitment notices, filter hundreds of student records against eligibility rules, draft personalized notifications, schedule events, and update spreadsheets—a repetitive, error-prone process.

## Proposed Solution
PlacePilot AI goes beyond a chat box by autonomously:
1. Extracting structured recruitment requirements from PDF/TXT notices using **Google Gemini (`gemini-3.5-flash-lite`)** with Pydantic schema validation.
2. Generating a validated multi-step **Execution Plan** using an explicit 11-tool allowlist.
3. Evaluating synthetic student records deterministically with per-student explanations (`ELIGIBLE`, `INELIGIBLE`, `NEEDS_REVIEW`).
4. Preparing personalized notification drafts and `.ics` calendar previews.
5. Pausing at a **Human Approval Gate** (`PENDING_APPROVAL`) before any external action.
6. Resuming automatically via a **SQLite-backed background worker** to generate `.xlsx` workbooks, `.ics` calendar files, `.eml` drafts / SMTP test emails, and a final execution report.

---

## System Architecture

```mermaid
flowchart LR
    UI["React + Vite + Tailwind UI"] -->|REST API| API["Flask Backend (:5000)"]
    API -->|Atomic Queue| DB[("SQLite + WAL")]
    Worker["Python Background Worker"] -->|Claim & Resume| DB
    Worker -->|Structured Extraction & Planning| Gemini["Google Gemini API"]
    Worker -->|Generate| Artifacts[("XLSX / ICS / EML Artifacts")]
    UI -->|X-Coordinator-Token| API
```

---

## All 11 Registered Tools
| Tool | Purpose | Approval Required |
|---|---|---|
| `get_students` | Retrieve PII-minimized synthetic student IDs | No |
| `read_agent_memory` | Read scoped persistent memory | No |
| `write_agent_memory` | Write scoped persistent memory | No |
| `evaluate_eligibility` | Deterministic CGPA/backlogs/dept/year/skills check | No |
| `prepare_notifications` | Draft personalized notifications for eligible students | No |
| `prepare_calendar_event` | Prepare event or deadline reminder preview | No |
| `request_approval` | Create immutable `Approval` record & pause job | No |
| `export_recruitment_sheet` | Generate 4-sheet `.xlsx` workbook (OpenPyXL) | **Yes** |
| `create_calendar_event` | Generate importable `.ics` calendar file | **Yes** |
| `send_test_email` | Send to `DEMO_RECIPIENT_EMAIL` or save `.eml` draft | **Yes** |
| `generate_execution_report` | Persist final execution report & metrics | No |

---

## Technology Stack
- **Frontend:** React 19, Vite, Tailwind CSS v4, React Router DOM, Lucide React, Recharts
- **Backend:** Python Flask, SQLAlchemy, Pydantic, PyMuPDF, Pandas, OpenPyXL, Gunicorn
- **AI:** Google Gemini API (`google-genai` SDK)
- **Database & Queue:** SQLite (WAL mode + foreign keys) with dedicated Python worker
- **Testing & Deployment:** Pytest, Vitest, Docker & Docker Compose

---

## Quick Start (Local)
```powershell
# 1. Backend & Worker
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe init_db.py
.\.venv\Scripts\python.exe run.py          # Terminal 1
.\.venv\Scripts\python.exe worker.py       # Terminal 2

# 2. Frontend
cd frontend
npm install
npm run dev                                # Terminal 3
```

## Docker Deployment
```bash
docker compose up --build -d
```

---

## Real Workflow Evidence (Live Gemini)
- **Model:** `gemini-3.5-flash-lite`
- **Dataset:** 32 synthetic students evaluated (**18 eligible**, **14 ineligible**, **0 needs review**, **56.25% eligibility rate**)
- **Artifacts Generated:** 4-sheet `.xlsx` eligibility workbook, `.ics` calendar event (`DTSTART:20261218T043000Z`), and `.eml` sample personalized notification draft

## Test Results
- **Backend (`pytest tests -v`):** **30 passed**
- **Frontend (`npm test`):** **4 passed**
- **Production Build (`npm run build`):** Built cleanly (`dist/`)

## Known Limitations
- Live SMTP delivery requires external SMTP credentials; without `SMTP_HOST`, the system safely generates `.eml` drafts (`DRAFT_CREATED`).
- Calendar integration generates importable `.ics` files rather than directly mutating external Google/Outlook calendars.

## Credits
Built with Flask, SQLAlchemy, Pydantic, Google Gen AI SDK, PyMuPDF, Pandas, OpenPyXL, React, Vite, Tailwind CSS, Recharts, and Lucide React.
