import { useEffect, useState } from "react";
import { Download, FileSpreadsheet } from "lucide-react";
import { api } from "../services/api";

export default function ArtifactsPage() {
  const [drives, setDrives] = useState([]);
  const [driveId, setDriveId] = useState(null);
  const [artifacts, setArtifacts] = useState([]);
  const [report, setReport] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    api.getDrives()
      .then((res) => {
        const list = res.drives || [];
        setDrives(list);
        if (list.length > 0) setDriveId(list[0].id);
      })
      .catch((err) => setError(err.message));
  }, []);

  useEffect(() => {
    if (!driveId) return;
    api.getDriveArtifacts(driveId)
      .then((res) => setArtifacts(res.artifacts || []))
      .catch((err) => setError(err.message));

    api.getJobs().then((jRes) => {
      const job = (jRes.jobs || []).find((j) => j.recruitment_drive_id === driveId);
      if (job) {
        api.getJobReport(job.id)
          .then((r) => setReport(r.report))
          .catch(() => setReport(null));
      }
    });
  }, [driveId]);

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Generated Artifacts & Report</h1>
          <p className="text-sm text-slate-500">
            Downloadable Excel reports (.xlsx), importable calendar files (.ics), and email drafts (.eml)
          </p>
        </div>
        <select
          aria-label="Select Drive"
          value={driveId || ""}
          onChange={(e) => setDriveId(Number(e.target.value))}
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
        >
          {drives.map((d) => (
            <option key={d.id} value={d.id}>
              {d.company_name || `Drive #${d.id}`}
            </option>
          ))}
        </select>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-rose-800 text-sm">
          {error}
        </div>
      )}

      <div className="bg-white rounded-xl border border-slate-200 divide-y divide-slate-100 shadow-xs">
        {artifacts.length === 0 ? (
          <p className="p-8 text-center text-sm text-slate-500">
            No artifacts generated for this drive yet.
          </p>
        ) : (
          artifacts.map((a) => (
            <div key={a.id} className="p-4 flex items-center justify-between gap-4">
              <div className="flex items-center gap-3">
                <FileSpreadsheet className="h-5 w-5 text-blue-600 shrink-0" />
                <div>
                  <p className="text-sm font-medium text-slate-900">{a.filename}</p>
                  <p className="text-xs text-slate-500">
                    {a.artifact_type} • {Math.round((a.size_bytes || 0) / 1024)} KB
                  </p>
                </div>
              </div>
              <a
                href={api.getArtifactDownloadUrl(a.id)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <Download className="h-3.5 w-3.5" /> Download
              </a>
            </div>
          ))
        )}
      </div>

      {report && (
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs space-y-3">
          <h2 className="text-base font-semibold text-slate-900">Execution Report</h2>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-sm">
            <div>
              <p className="text-xs text-slate-500">Approval</p>
              <p className="font-semibold">{report.approval_status}</p>
            </div>
            <div>
              <p className="text-xs text-slate-500">Duration</p>
              <p className="font-semibold">{report.job?.execution_duration_seconds ?? "N/A"}s</p>
            </div>
            <div>
              <p className="text-xs text-slate-500">Eligible</p>
              <p className="font-semibold">{report.eligibility_statistics?.eligible_count ?? 0}</p>
            </div>
            <div>
              <p className="text-xs text-slate-500">Est. Manual Workload (Estimate)</p>
              <p className="font-semibold">{report.estimated_manual_workload?.estimated_minutes ?? 0} mins</p>
            </div>
          </div>
          <p className="text-xs text-slate-500">
            Assumption: {report.estimated_manual_workload?.assumptions}
          </p>
        </div>
      )}
    </div>
  );
}
