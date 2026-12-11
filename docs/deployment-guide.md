# PlacePilot AI — Deployment Guide

## 1. Architecture Overview
PlacePilot AI consists of three coordinated services:
- **Backend (`backend/`)**: Python Flask REST API (`gunicorn` in production, `run.py` in development) on port `5000`.
- **Background Worker (`backend/worker.py`)**: Dedicated Python worker polling the SQLite `agent_jobs` queue with atomic claiming, lease recovery, and exponential backoff retries.
- **Frontend (`frontend/`)**: React + Vite + Tailwind CSS SPA served by Nginx on port `5173` (mapped to container port `80`) with `/api/` reverse proxying and React Router fallback.

---

## 2. Prerequisites
- Python 3.12+ (tested on 3.14.6)
- Node.js 20+ (tested on v24.18.0)
- Docker & Docker Compose (optional, for containerized deployment)
- A valid `GEMINI_API_KEY` and `COORDINATOR_TOKEN` in `.env`

---

## 3. Environment Configuration
Copy `.env.example` to `.env` in the repository root and set:
- `GEMINI_API_KEY`: Your Google Gemini API key
- `GEMINI_MODEL`: `gemini-3.5-flash-lite`
- `COORDINATOR_TOKEN`: Runtime secret for approving/rejecting/retrying/cancelling jobs
- `DATABASE_URL`: `sqlite:///placepilot.db` (or `sqlite:////data/db/placepilot.db` in Docker)
- `ARTIFACTS_DIR`: `artifacts` (or `/data/artifacts` in Docker)

> **Security Note:** `.env` is excluded from Git via `.gitignore` and never embedded into Docker images or the frontend bundle.

---

## 4. Local Startup Commands (Windows PowerShell)
```powershell
# 1. Initialize DB & import 32 synthetic students
cd backend
.\.venv\Scripts\python.exe init_db.py

# 2. Start Flask Backend (Terminal 1)
.\.venv\Scripts\python.exe run.py

# 3. Start Background Worker (Terminal 2)
.\.venv\Scripts\python.exe worker.py

# 4. Start Frontend (Terminal 3)
cd ..\frontend
npm run dev
```

---

## 5. Docker Compose Production Deployment
```bash
docker compose up --build -d
```
- **Frontend:** `http://localhost:5173`
- **Backend Health:** `http://localhost:5000/api/health`
- **Worker Status:** `http://localhost:5000/api/worker/status`

To stop:
```bash
docker compose down
```

---

## 6. Troubleshooting
- **Worker shows `OFFLINE`:** Ensure `worker.py` (or the `worker` Docker service) is running and sharing the same `DATABASE_URL`.
- **401 Unauthorized on Approval:** Enter the exact `COORDINATOR_TOKEN` from `.env` in the Human Approval Center.
- **Gemini `404 NOT_FOUND`:** Ensure `GEMINI_MODEL=gemini-3.5-flash-lite` is set in `.env`.
