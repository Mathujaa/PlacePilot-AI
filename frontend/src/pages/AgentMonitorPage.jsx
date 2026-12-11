import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { AlertTriangle, CheckSquare, RefreshCw, XCircle } from "lucide-react";
import { api } from "../services/api";
import StatusBadge from "../components/StatusBadge";
import { useCoordinator } from "../context/CoordinatorContext";

const TERMINAL_STATES = new Set(["COMPLETED", "FAILED", "REJECTED", "CANCELLED"]);

export default function AgentMonitorPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const jobIdParam = searchParams.get("jobId");
  const { coordinatorToken, addToast } = useCoordinator();

  const [jobs, setJobs] = useState([]);
  const [selectedJobId, setSelectedJobId] = useState(jobIdParam ? Number(jobIdParam) : null);
  const [progress, setProgress] = useState(null);
  const [plan, setPlan] = useState(null);
  const [tools, setTools] = useState([]);
  const [logs, setLogs] = useState([]);
  const [drive, setDrive] = useState(null);
  const [worker, setWorker] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    api.getJobs()
      .then((res) => {
        const list = res.jobs || [];
        setJobs(list);
        if (!selectedJobId && list.length > 0) {
          setSelectedJobId(list[0].id);
          setSearchParams({ jobId: String(list[0].id) }, { replace: true });
        }
      })
      .catch((err) => setError(err.message));
  }, []);

  useEffect(() => {
    if (!selectedJobId) return;
    let active = true;
    let timer = null;

    async function fetchDetails() {
      try {
        const [p, pl, t, l, w, j] = await Promise.all([
          api.getJobProgress(selectedJobId),
          api.getJobPlan(selectedJobId),
          api.getJobTools(selectedJobId),
          api.getJobLogs(selectedJobId),
          api.getWorkerStatus(),
          api.getJob(selectedJobId),
        ]);
        if (!active) return;
        setProgress(p);
        setPlan(pl.execution_plan);
        setTools(t.tool_executions || []);
        setLogs(l.logs || []);
        setWorker(w);
        if (j.job?.recruitment_drive_id) {
          const d = await api.getDrive(j.job.recruitment_drive_id);
          if (active) setDrive(d.drive);
        }
        if (!TERMINAL_STATES.has(p.status) && active) {
          timer = setTimeout(fetchDetails, 2500);
        }
      } catch (err) {
        if (active) setError(err.message);
      }
    }

    fetchDetails();
    return () => {
      active = false;
      if (timer) clearTimeout(timer);
    };
  }, [selectedJobId]);

  const handleRetry = async () => {
    try {
      await api.retryJob(selectedJobId, coordinatorToken);
      addToast("Job queued for retry.", "success");
    } catch (err) {
      addToast(err.message, "error");
    }
  };

  const handleCancel = async () => {
    try {
      await api.cancelJob(selectedJobId, coordinatorToken);
      addToast("Job cancelled.", "info");
    } catch (err) {
      addToast(err.message, "error");
    }
  };

  if (error) {
    return (
      <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-rose-800 text-sm">
        {error}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Agent Execution Monitor</h1>
          <p className="text-sm text-slate-500">
            Live workflow progress, extracted criteria, and tool execution timeline
          </p>
        </div>
        <div className="flex items-center gap-3">
          <select
            aria-label="Select Job"
            value={selectedJobId || ""}
            onChange={(e) => {
              const id = Number(e.target.value);
              setSelectedJobId(id);
              setSearchParams({ jobId: String(id) });
            }}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
          >
            {jobs.map((j) => (
              <option key={j.id} value={j.id}>
                Job #{j.id} ({j.status})
              </option>
            ))}
          </select>
          {worker && <StatusBadge status={worker.worker_status} />}
        </div>
      </div>

      {!selectedJobId || !progress ? (
        <div className="bg-white rounded-xl border border-slate-200 p-8 text-center text-sm text-slate-500">
          No jobs found. Create a recruitment drive to start the agent.
        </div>
      ) : (
        <>
          {progress.status === "PENDING_APPROVAL" && (
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
              <div className="flex items-center gap-3 text-amber-900 text-sm">
                <AlertTriangle className="h-5 w-5 text-amber-600 shrink-0" />
                <span>
                  <strong>Human Approval Required:</strong> External actions are paused until a coordinator reviews and approves them.
                </span>
              </div>
              <Link
                to="/approvals"
                className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-amber-600 text-white text-sm font-medium hover:bg-amber-700 shrink-0"
              >
                <CheckSquare className="h-4 w-4" />
                Review & Approve
              </Link>
            </div>
          )}

          {/* Progress Summary Card */}
          <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <h2 className="text-lg font-semibold text-slate-900">
                  {drive?.company_name || `Drive #${drive?.id || ""}`} — {drive?.job_role || "Extracting..."}
                </h2>
                <p className="text-xs text-slate-500">
                  Job #{progress.job_id} • Step {progress.completed_steps} of {progress.total_steps} • Duration:{" "}
                  {progress.execution_duration_seconds != null ? `${progress.execution_duration_seconds}s` : "Pending"}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <StatusBadge status={progress.status} />
                {progress.status === "FAILED" && (
                  <button
                    type="button"
                    onClick={handleRetry}
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-medium hover:bg-slate-50"
                  >
                    <RefreshCw className="h-3.5 w-3.5" /> Retry
                  </button>
                )}
                {!TERMINAL_STATES.has(progress.status) && (
                  <button
                    type="button"
                    onClick={handleCancel}
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-rose-200 text-rose-700 text-xs font-medium hover:bg-rose-50"
                  >
                    <XCircle className="h-3.5 w-3.5" /> Cancel
                  </button>
                )}
              </div>
            </div>

            <div className="w-full bg-slate-100 rounded-full h-2.5 overflow-hidden">
              <div
                className="bg-blue-600 h-2.5 transition-all duration-300"
                style={{ width: `${progress.progress_percentage}%` }}
              />
            </div>

            {progress.error_message && (
              <p className="text-xs text-rose-700 bg-rose-50 p-2.5 rounded-lg border border-rose-200">
                Error: {progress.error_message} (Attempts: {progress.attempt_count}/{progress.max_retries})
              </p>
            )}
          </div>

          {/* Plan + Extracted Requirements */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs">
              <h3 className="text-base font-semibold text-slate-900 mb-3">
                Execution Plan
              </h3>
              {!plan ? (
                <p className="text-sm text-slate-500">Waiting for AI planner...</p>
              ) : (
                <ol className="space-y-2.5">
                  {(plan.steps || []).map((step, idx) => {
                    const exec = tools.find(
                      (t) => t.idempotency_key === `job:${progress.job_id}:step:${step.step_id}:${step.tool_name}`
                    );
                    const stepStatus = exec?.status || (idx < progress.current_step ? "COMPLETED" : step.status);
                    return (
                      <li
                        key={step.step_id}
                        className="flex items-start justify-between gap-3 p-3 rounded-lg border border-slate-100 bg-slate-50"
                      >
                        <div>
                          <p className="text-sm font-medium text-slate-900">
                            {idx + 1}. {step.tool_name}
                          </p>
                          <p className="text-xs text-slate-500">{step.purpose}</p>
                        </div>
                        <StatusBadge status={stepStatus} />
                      </li>
                    );
                  })}
                </ol>
              )}
            </div>

            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs">
              <h3 className="text-base font-semibold text-slate-900 mb-3">
                Extracted Requirements
              </h3>
              {!drive?.extracted_requirements ? (
                <p className="text-sm text-slate-500">Waiting for structured extraction...</p>
              ) : (
                <dl className="grid grid-cols-2 gap-3 text-sm">
                  <div>
                    <dt className="text-xs text-slate-500">Min CGPA</dt>
                    <dd className="font-medium">{drive.extracted_requirements.minimum_cgpa ?? "Unspecified"}</dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">Max Backlogs</dt>
                    <dd className="font-medium">{drive.extracted_requirements.maximum_active_backlogs ?? "Unspecified"}</dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">Departments</dt>
                    <dd className="font-medium">
                      {(drive.extracted_requirements.eligible_departments || []).join(", ") || "Unspecified"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">Graduation Years</dt>
                    <dd className="font-medium">
                      {(drive.extracted_requirements.allowed_graduation_years || []).join(", ") || "Unspecified"}
                    </dd>
                  </div>
                </dl>
              )}

              <h3 className="text-base font-semibold text-slate-900 mt-6 mb-3">
                Observable Timeline
              </h3>
              <div className="space-y-2 max-h-56 overflow-y-auto">
                {logs.map((log) => (
                  <div key={log.id} className="text-xs border-l-2 border-blue-500 pl-3 py-1">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-slate-800">{log.event_type}</span>
                      <span className="text-slate-400">
                        {log.created_at ? new Date(log.created_at).toLocaleTimeString() : ""}
                      </span>
                    </div>
                    <p className="text-slate-600">{log.decision_summary}</p>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
