import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  AlertTriangle,
  CheckSquare,
  PlusCircle,
  Server,
  Users,
  Briefcase,
} from "lucide-react";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
} from "recharts";
import { api } from "../services/api";
import StatusBadge from "../components/StatusBadge";

export default function DashboardPage() {
  const [stats, setStats] = useState(null);
  const [worker, setWorker] = useState(null);
  const [drives, setDrives] = useState([]);
  const [jobs, setJobs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    let active = true;
    async function load() {
      setLoading(true);
      setError(null);
      try {
        const [s, w, d, j] = await Promise.all([
          api.getDashboardStats(),
          api.getWorkerStatus(),
          api.getDrives(),
          api.getJobs(),
        ]);
        if (!active) return;
        setStats(s);
        setWorker(w);
        setDrives(d.drives || []);
        setJobs(j.jobs || []);
      } catch (err) {
        if (active) setError(err.message);
      } finally {
        if (active) setLoading(false);
      }
    }
    load();
    return () => {
      active = false;
    };
  }, []);

  if (loading) {
    return (
      <div className="space-y-4">
        <div className="h-8 w-48 bg-slate-200 rounded animate-pulse" />
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="h-28 bg-white rounded-xl border border-slate-200 animate-pulse" />
          ))}
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-rose-800 flex items-center gap-3">
        <AlertTriangle className="h-5 w-5 shrink-0" />
        <div>
          <p className="font-semibold">Backend Connection Error</p>
          <p className="text-sm">{error}</p>
        </div>
      </div>
    );
  }

  const chartData = [
    { name: "Queued", count: worker?.queued_jobs ?? 0 },
    { name: "Running", count: worker?.running_jobs ?? 0 },
    { name: "Approval", count: worker?.pending_approvals ?? 0 },
    { name: "Completed", count: worker?.completed_jobs ?? 0 },
    { name: "Failed", count: worker?.failed_jobs ?? 0 },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Dashboard</h1>
          <p className="text-sm text-slate-500">
            Autonomous campus placement workflow overview
          </p>
        </div>
        <div className="flex items-center gap-3">
          <Link
            to="/approvals"
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg border border-slate-300 bg-white text-sm font-medium text-slate-700 hover:bg-slate-50"
          >
            <CheckSquare className="h-4 w-4 text-amber-600" />
            Pending Approvals ({stats?.pending_approvals ?? 0})
          </Link>
          <Link
            to="/drives/new"
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-600 text-sm font-medium text-white hover:bg-blue-700"
          >
            <PlusCircle className="h-4 w-4" />
            New Drive
          </Link>
        </div>
      </div>

      {worker?.worker_status !== "ONLINE" && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-amber-900 flex items-center gap-3">
          <AlertTriangle className="h-5 w-5 text-amber-600 shrink-0" />
          <div className="text-sm">
            <span className="font-semibold">Background worker is OFFLINE.</span>{" "}
            Start it with <code className="bg-amber-100 px-1.5 py-0.5 rounded">python worker.py</code> in <code className="bg-amber-100 px-1.5 py-0.5 rounded">backend/</code> to process queued jobs automatically.
          </div>
        </div>
      )}

      {/* KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs">
          <div className="flex items-center justify-between text-slate-500 text-sm">
            <span>Synthetic Students</span>
            <Users className="h-4 w-4 text-blue-600" />
          </div>
          <p className="mt-2 text-2xl font-bold text-slate-900">
            {stats?.total_students ?? 0}
          </p>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs">
          <div className="flex items-center justify-between text-slate-500 text-sm">
            <span>Recruitment Drives</span>
            <Briefcase className="h-4 w-4 text-indigo-600" />
          </div>
          <p className="mt-2 text-2xl font-bold text-slate-900">
            {stats?.total_drives ?? 0}
          </p>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs">
          <div className="flex items-center justify-between text-slate-500 text-sm">
            <span>Pending Approvals</span>
            <CheckSquare className="h-4 w-4 text-amber-600" />
          </div>
          <p className="mt-2 text-2xl font-bold text-slate-900">
            {stats?.pending_approvals ?? 0}
          </p>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs">
          <div className="flex items-center justify-between text-slate-500 text-sm">
            <span>Background Worker</span>
            <Server className="h-4 w-4 text-slate-600" />
          </div>
          <div className="mt-2 flex items-center gap-2">
            <StatusBadge status={worker?.worker_status || "OFFLINE"} />
          </div>
          <p className="mt-1 text-xs text-slate-400 truncate">
            {worker?.last_heartbeat
              ? `Heartbeat: ${new Date(worker.last_heartbeat).toLocaleTimeString()}`
              : "No heartbeat recorded"}
          </p>
        </div>
      </div>

      {/* Chart + Recent Drives */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs">
          <h2 className="text-base font-semibold text-slate-900 mb-4">
            Job Status Distribution
          </h2>
          <div className="h-60">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData}>
                <XAxis dataKey="name" tick={{ fontSize: 12 }} />
                <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
                <Tooltip />
                <Bar dataKey="count" fill="#2563eb" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-base font-semibold text-slate-900">
              Recent Recruitment Drives
            </h2>
            <Link to="/monitor" className="text-xs font-medium text-blue-600 hover:underline">
              Open Monitor
            </Link>
          </div>
          {drives.length === 0 ? (
            <p className="text-sm text-slate-500 py-8 text-center">
              No recruitment drives yet. Create one to start the agent.
            </p>
          ) : (
            <div className="divide-y divide-slate-100">
              {drives.slice(0, 5).map((d) => {
                const job = jobs.find((j) => j.recruitment_drive_id === d.id);
                return (
                  <div key={d.id} className="py-3 flex items-center justify-between gap-3">
                    <div className="min-w-0">
                      <p className="text-sm font-medium text-slate-900 truncate">
                        {d.company_name || `Drive #${d.id}`}
                      </p>
                      <p className="text-xs text-slate-500 truncate">
                        {d.job_role || "Pending AI extraction"}
                      </p>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      <StatusBadge status={job?.status || d.status} />
                      {job && (
                        <Link
                          to={`/monitor?jobId=${job.id}`}
                          className="text-xs text-blue-600 hover:underline inline-flex items-center gap-1"
                        >
                          <Activity className="h-3.5 w-3.5" />
                          View
                        </Link>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
