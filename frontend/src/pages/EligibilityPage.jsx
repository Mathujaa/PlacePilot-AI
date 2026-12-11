import { useEffect, useState } from "react";
import { ChevronDown, ChevronRight, Search } from "lucide-react";
import { api } from "../services/api";
import StatusBadge from "../components/StatusBadge";

export default function EligibilityPage() {
  const [drives, setDrives] = useState([]);
  const [driveId, setDriveId] = useState(null);
  const [summary, setSummary] = useState(null);
  const [results, setResults] = useState([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [deptFilter, setDeptFilter] = useState("");
  const [search, setSearch] = useState("");
  const [expandedId, setExpandedId] = useState(null);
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
    Promise.all([
      api.getDriveEligibilitySummary(driveId),
      api.getDriveEligibility(driveId, {
        status: statusFilter || undefined,
        department: deptFilter || undefined,
      }),
    ])
      .then(([s, r]) => {
        setSummary(s);
        setResults(r.results || []);
      })
      .catch((err) => setError(err.message));
  }, [driveId, statusFilter, deptFilter]);

  const filtered = results.filter((r) => {
    if (!search.trim()) return true;
    const q = search.toLowerCase();
    return (
      r.registration_number.toLowerCase().includes(q) ||
      r.name.toLowerCase().includes(q)
    );
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Eligibility Results</h1>
          <p className="text-xs text-slate-500">
            Preliminary deterministic eligibility checks for coordinator review — not final employment decisions.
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

      {summary && (
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-4">
          <div className="bg-white rounded-xl border border-slate-200 p-4">
            <p className="text-xs text-slate-500">Total Evaluated</p>
            <p className="text-xl font-bold">{summary.total_evaluated}</p>
          </div>
          <div className="bg-white rounded-xl border border-slate-200 p-4">
            <p className="text-xs text-slate-500">Eligible</p>
            <p className="text-xl font-bold text-emerald-600">{summary.eligible_count}</p>
          </div>
          <div className="bg-white rounded-xl border border-slate-200 p-4">
            <p className="text-xs text-slate-500">Ineligible</p>
            <p className="text-xl font-bold text-rose-600">{summary.ineligible_count}</p>
          </div>
          <div className="bg-white rounded-xl border border-slate-200 p-4">
            <p className="text-xs text-slate-500">Needs Review</p>
            <p className="text-xl font-bold text-amber-600">{summary.needs_review_count}</p>
          </div>
          <div className="bg-white rounded-xl border border-slate-200 p-4">
            <p className="text-xs text-slate-500">Eligibility %</p>
            <p className="text-xl font-bold text-blue-600">{summary.eligibility_percentage}%</p>
          </div>
        </div>
      )}

      {/* Filters */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 flex flex-wrap gap-3 items-center">
        <div className="relative flex-1 min-w-48">
          <Search className="h-4 w-4 text-slate-400 absolute left-3 top-2.5" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by registration # or name..."
            className="w-full pl-9 pr-3 py-2 rounded-lg border border-slate-300 text-sm"
          />
        </div>
        <select
          aria-label="Filter by Status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
        >
          <option value="">All Statuses</option>
          <option value="ELIGIBLE">ELIGIBLE</option>
          <option value="INELIGIBLE">INELIGIBLE</option>
          <option value="NEEDS_REVIEW">NEEDS_REVIEW</option>
        </select>
        <select
          aria-label="Filter by Department"
          value={deptFilter}
          onChange={(e) => setDeptFilter(e.target.value)}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
        >
          <option value="">All Departments</option>
          <option value="CSE">CSE</option>
          <option value="IT">IT</option>
          <option value="AI&DS">AI&DS</option>
          <option value="ECE">ECE</option>
          <option value="EEE">EEE</option>
          <option value="MECH">MECH</option>
          <option value="CIVIL">CIVIL</option>
        </select>
      </div>

      {/* Table */}
      <div className="bg-white rounded-xl border border-slate-200 overflow-x-auto shadow-xs">
        <table className="w-full text-sm text-left">
          <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
            <tr>
              <th className="px-4 py-3" />
              <th className="px-4 py-3">Reg #</th>
              <th className="px-4 py-3">Name</th>
              <th className="px-4 py-3">Dept</th>
              <th className="px-4 py-3">CGPA</th>
              <th className="px-4 py-3">Backlogs</th>
              <th className="px-4 py-3">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-slate-500">
                  No eligibility records found.
                </td>
              </tr>
            ) : (
              filtered.map((r) => {
                const isOpen = expandedId === r.student_id;
                return (
                  <>
                    <tr
                      key={r.student_id}
                      onClick={() => setExpandedId(isOpen ? null : r.student_id)}
                      className="hover:bg-slate-50 cursor-pointer"
                    >
                      <td className="px-4 py-3">
                        {isOpen ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                      </td>
                      <td className="px-4 py-3 font-medium">{r.registration_number}</td>
                      <td className="px-4 py-3">{r.name}</td>
                      <td className="px-4 py-3">{r.department}</td>
                      <td className="px-4 py-3">{r.cgpa}</td>
                      <td className="px-4 py-3">{r.active_backlogs}</td>
                      <td className="px-4 py-3">
                        <StatusBadge status={r.eligibility_status} />
                      </td>
                    </tr>
                    {isOpen && (
                      <tr key={`${r.student_id}-detail`} className="bg-slate-50">
                        <td colSpan={7} className="px-6 py-3 text-xs space-y-1">
                          <p>
                            <strong>Passed:</strong> {(r.reasons?.passed_criteria || []).join(", ") || "None"}
                          </p>
                          <p>
                            <strong>Failed:</strong> {(r.reasons?.failed_criteria || []).join(", ") || "None"}
                          </p>
                          <p>
                            <strong>Explanations:</strong> {(r.reasons?.explanations || []).join(" | ")}
                          </p>
                        </td>
                      </tr>
                    )}
                  </>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
