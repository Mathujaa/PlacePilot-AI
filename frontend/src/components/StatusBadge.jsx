const STYLES = {
  QUEUED: "bg-slate-100 text-slate-700 border-slate-300",
  RUNNING: "bg-blue-50 text-blue-700 border-blue-200",
  PENDING_APPROVAL: "bg-amber-50 text-amber-800 border-amber-200",
  APPROVED: "bg-indigo-50 text-indigo-700 border-indigo-200",
  COMPLETED: "bg-emerald-50 text-emerald-700 border-emerald-200",
  SUCCEEDED: "bg-emerald-50 text-emerald-700 border-emerald-200",
  SUCCESS: "bg-emerald-50 text-emerald-700 border-emerald-200",
  FAILED: "bg-rose-50 text-rose-700 border-rose-200",
  REJECTED: "bg-rose-50 text-rose-700 border-rose-200",
  CANCELLED: "bg-slate-100 text-slate-600 border-slate-300",
  ELIGIBLE: "bg-emerald-50 text-emerald-700 border-emerald-200",
  INELIGIBLE: "bg-rose-50 text-rose-700 border-rose-200",
  NEEDS_REVIEW: "bg-amber-50 text-amber-800 border-amber-200",
  ONLINE: "bg-emerald-50 text-emerald-700 border-emerald-200",
  OFFLINE: "bg-rose-50 text-rose-700 border-rose-200",
  WARNING: "bg-amber-50 text-amber-800 border-amber-200",
  PAUSED: "bg-amber-50 text-amber-800 border-amber-200",
};

export default function StatusBadge({ status }) {
  const key = (status || "UNKNOWN").toUpperCase();
  const cls = STYLES[key] || "bg-slate-100 text-slate-700 border-slate-200";
  return (
    <span
      className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium border ${cls}`}
    >
      {key.replaceAll("_", " ")}
    </span>
  );
}
