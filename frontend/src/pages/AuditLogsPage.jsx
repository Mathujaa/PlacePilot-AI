import { useEffect, useState } from "react";
import { api } from "../services/api";
import StatusBadge from "../components/StatusBadge";

export default function AuditLogsPage() {
  const [jobs, setJobs] = useState([]);
  const [jobId, setJobId] = useState(null);
  const [logs, setLogs] = useState([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [error, setError] = useState(null);

  useEffect(() => {
    api.getJobs()
      .then((res) => {
        const list = res.jobs || [];
        setJobs(list);
        if (list.length > 0) setJobId(list[0].id);
      })
      .catch((err) => setError(err.message));
  }, []);

  useEffect(() => {
    if (!jobId) return;
    api.getJobLogs(jobId)
      .then((res) => setLogs(res.logs || []))
      .catch((err) => setError(err.message));
  }, [jobId]);

  const filtered = logs.filter((l) =>
    statusFilter ? l.status === statusFilter : true
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Audit Logs & Workflow History</h1>
          <p className="text-sm text-slate-500">
            Immutable, sanitized execution records
          </p>
        </div>
        <div className="flex gap-2">
          <select
            aria-label="Select Job"
            value={jobId || ""}
            onChange={(e) => setJobId(Number(e.target.value))}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          >
            {jobs.map((j) => (
              <option key={j.id} value={j.id}>
                Job #{j.id} ({j.status})
              </option>
            ))}
          </select>
          <select
            aria-label="Filter by Status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          >
            <option value="">All</option>
            <option value="SUCCESS">SUCCESS</option>
            <option value="PAUSED">PAUSED</option>
            <option value="WARNING">WARNING</option>
            <option value="FAILED">FAILED</option>
          </select>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-rose-800 text-sm">
          {error}
        </div>
      )}

      <div className="bg-white rounded-xl border border-slate-200 overflow-x-auto shadow-xs">
        <table className="w-full text-sm text-left">
          <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
            <tr>
              <th className="px-4 py-3">Time</th>
              <th className="px-4 py-3">Event</th>
              <th className="px-4 py-3">Action</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3">Summary</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={5} className="px-4 py-8 text-center text-slate-500">
                  No audit logs found.
                </td>
              </tr>
            ) : (
              filtered.map((log) => (
                <tr key={log.id} className="hover:bg-slate-50">
                  <td className="px-4 py-3 text-xs text-slate-500 whitespace-nowrap">
                    {log.created_at ? new Date(log.created_at).toLocaleString() : ""}
                  </td>
                  <td className="px-4 py-3 font-medium">{log.event_type}</td>
                  <td className="px-4 py-3 text-slate-600">{log.action}</td>
                  <td className="px-4 py-3">
                    <StatusBadge status={log.status} />
                  </td>
                  <td className="px-4 py-3 text-slate-700">{log.decision_summary}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
