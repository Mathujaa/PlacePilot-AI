# PlacePilot AI — 3-Minute Demo Video Script

- **0:00–0:20 — Introduction & Problem:** Show PlacePilot AI Dashboard. Explain how placement coordinators manually parse notices and filter student sheets.
- **0:20–0:40 — Notice Submission:** Navigate to **Create Drive**, upload a PDF/TXT notice (or click **Use Sample Notice**), and click **Submit & Queue Workflow**.
- **0:40–1:10 — Live AI Extraction & Planning:** On **Agent Monitor**, show the worker claiming the job, Gemini extracting structured criteria, generating the multi-step plan, and executing `get_students` and `evaluate_eligibility`.
- **1:10–1:35 — Eligibility Results:** Open **Eligibility**, filter by department/status, and expand a student row to show passed/failed criteria explanations.
- **1:35–1:55 — Human Approval:** Open **Approvals**, enter the runtime `COORDINATOR_TOKEN` (never show `.env`), and click **Approve**.
- **1:55–2:25 — Automatic Resumption & Artifacts:** Return to **Agent Monitor** (now `COMPLETED`), then open **Artifacts** to download `.xlsx`, `.ics`, and `.eml`.
- **2:25–2:45 — Audit Logs & Execution Report:** Open **Audit & Memory** to show immutable, sanitized decision logs.
- **2:45–3:00 — Safety, Innovation & Conclusion:** Summarize human-in-the-loop safety, deterministic rules, and autonomous background execution.
