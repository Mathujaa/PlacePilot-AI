import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { FileText, Upload, Sparkles, AlertCircle } from "lucide-react";
import { api } from "../services/api";
import { useCoordinator } from "../context/CoordinatorContext";

const SAMPLE_NOTICE = `CAMPUS RECRUITMENT NOTICE — 2026 BATCH

Company: NovaTech Cloud Systems Pvt. Ltd.
Role: Software Development Engineer (SDE - 1)
Compensation: 12.5 LPA
Job Location: Bengaluru (Hybrid)

Eligibility Criteria:
- Eligible Departments: CSE, IT, AI&DS, ECE
- Minimum CGPA: 7.50 (on a 10-point scale)
- Graduation Year: 2026
- Active Backlogs: 0 (No active backlogs allowed)

Selection Process:
1. Online Coding & Aptitude Assessment — 2026-12-18 at 10:00 AM IST
Application Deadline: 2026-12-16, 05:00 PM IST`;

export default function CreateDrivePage() {
  const navigate = useNavigate();
  const { addToast } = useCoordinator();
  const [noticeText, setNoticeText] = useState("");
  const [file, setFile] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);

  const handleFileChange = (selected) => {
    setError(null);
    if (!selected) return;
    const name = selected.name.toLowerCase();
    if (!name.endsWith(".pdf") && !name.endsWith(".txt")) {
      setError("Unsupported file type. Please upload a .pdf or .txt file.");
      return;
    }
    if (selected.size > 5 * 1024 * 1024) {
      setError("File exceeds 5 MB limit.");
      return;
    }
    setFile(selected);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError(null);
    if (!file && noticeText.trim().length < 10) {
      setError("Please upload a PDF/TXT file or enter at least 10 characters of notice text.");
      return;
    }

    setSubmitting(true);
    try {
      let res;
      if (file) {
        const fd = new FormData();
        fd.append("file", file);
        res = await api.createDriveFile(fd);
      } else {
        res = await api.createDriveText({ original_notice: noticeText.trim() });
      }
      addToast(`Drive #${res.drive.id} queued for autonomous processing.`, "success");
      navigate(`/monitor?jobId=${res.job.id}`);
    } catch (err) {
      setError(err.message);
      addToast(err.message, "error");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="max-w-3xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Create Recruitment Drive</h1>
        <p className="text-sm text-slate-500">
          Upload a PDF/TXT notice or paste plain text. The background worker will automatically extract criteria, plan, and evaluate eligibility.
        </p>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-rose-800 flex items-center gap-3 text-sm">
          <AlertCircle className="h-5 w-5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <form onSubmit={handleSubmit} className="bg-white rounded-xl border border-slate-200 p-6 shadow-xs space-y-5">
        <div>
          <label className="block text-sm font-medium text-slate-700 mb-2">
            Upload Notice (.pdf or .txt)
          </label>
          <div
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              handleFileChange(e.dataTransfer.files?.[0]);
            }}
            className="border-2 border-dashed border-slate-300 rounded-xl p-6 text-center hover:border-blue-400 transition"
          >
            <Upload className="h-8 w-8 text-slate-400 mx-auto mb-2" />
            <p className="text-sm text-slate-600">
              Drag and drop a PDF or TXT file here, or{" "}
              <label className="text-blue-600 font-medium cursor-pointer hover:underline">
                browse
                <input
                  type="file"
                  accept=".pdf,.txt"
                  className="hidden"
                  onChange={(e) => handleFileChange(e.target.files?.[0])}
                />
              </label>
            </p>
            {file && (
              <p className="mt-2 text-xs font-medium text-emerald-700">
                Selected: {file.name} ({Math.round(file.size / 1024)} KB)
              </p>
            )}
          </div>
        </div>

        <div className="relative flex py-1 items-center">
          <div className="grow border-t border-slate-200" />
          <span className="shrink mx-4 text-xs text-slate-400 uppercase">Or paste text</span>
          <div className="grow border-t border-slate-200" />
        </div>

        <div>
          <div className="flex items-center justify-between mb-2">
            <label htmlFor="notice-text" className="text-sm font-medium text-slate-700">
              Recruitment Notice Text
            </label>
            <button
              type="button"
              onClick={() => {
                setFile(null);
                setNoticeText(SAMPLE_NOTICE);
              }}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-blue-600 hover:underline"
            >
              <Sparkles className="h-3.5 w-3.5" />
              Use Sample Notice
            </button>
          </div>
          <textarea
            id="notice-text"
            rows={8}
            value={noticeText}
            onChange={(e) => setNoticeText(e.target.value)}
            placeholder="Paste unstructured company recruitment notice..."
            className="w-full rounded-lg border border-slate-300 p-3 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
        </div>

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={submitting}
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-blue-600 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
          >
            <FileText className="h-4 w-4" />
            {submitting ? "Submitting..." : "Submit & Queue Workflow"}
          </button>
        </div>
      </form>
    </div>
  );
}
