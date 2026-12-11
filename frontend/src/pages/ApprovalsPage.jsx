import { useEffect, useState } from "react";
import { Check, KeyRound, X } from "lucide-react";
import { api } from "../services/api";
import StatusBadge from "../components/StatusBadge";
import { useCoordinator } from "../context/CoordinatorContext";

export default function ApprovalsPage() {
  const { coordinatorToken, setCoordinatorToken, addToast } = useCoordinator();
  const [approvals, setApprovals] = useState([]);
  const [reason, setReason] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.getPendingApprovals();
      setApprovals(res.approvals || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleDecision = async (id, action) => {
    try {
      if (action === "approve") {
        await api.approveAction(id, coordinatorToken, { reason: reason || undefined });
        addToast("Approved! Background worker will resume execution.", "success");
      } else {
        await api.rejectAction(id, coordinatorToken, { reason: reason || "Rejected by coordinator" });
        addToast("Rejected. Workflow transitioned to REJECTED.", "info");
      }
      setReason("");
      load();
    } catch (err) {
      addToast(err.message, "error");
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Human Approval Center</h1>
        <p className="text-sm text-slate-500">
          Review and authorize proposed external actions. Token is kept in memory only.
        </p>
      </div>

      {/* Runtime Coordinator Token */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 flex flex-col sm:flex-row sm:items-center gap-3">
        <div className="flex items-center gap-2 text-sm font-medium text-slate-700">
          <KeyRound className="h-4 w-4 text-blue-600" />
          <span>Coordinator Token:</span>
        </div>
        <input
          type="password"
          value={coordinatorToken}
          onChange={(e) => setCoordinatorToken(e.target.value)}
          placeholder="Enter runtime COORDINATOR_TOKEN..."
          className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
        />
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-rose-800 text-sm">
          {error}
        </div>
      )}

      {loading ? (
        <div className="h-32 bg-white rounded-xl border border-slate-200 animate-pulse" />
      ) : approvals.length === 0 ? (
        <div className="bg-white rounded-xl border border-slate-200 p-8 text-center text-sm text-slate-500">
          No pending approval requests.
        </div>
      ) : (
        <div className="space-y-4">
          {approvals.map((a) => (
            <div key={a.id} className="bg-white rounded-xl border border-slate-200 p-5 shadow-xs space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-base font-semibold text-slate-900">
                    Approval Request #{a.id} (Job #{a.agent_job_id})
                  </h2>
                  <p className="text-xs text-slate-400">
                    Payload Hash: {a.action_payload_hash?.slice(0, 16)}...
                  </p>
                </div>
                <StatusBadge status={a.status} />
              </div>

              <ul className="space-y-1.5 text-sm text-slate-700 bg-slate-50 p-3 rounded-lg border border-slate-100">
                {(a.proposed_actions || []).map((act, idx) => (
                  <li key={idx}>
                    <strong>{act.tool_name}:</strong> {act.description}
                    {Array.isArray(act.missing_or_ambiguous_fields) && act.missing_or_ambiguous_fields.length > 0 && (
                      <div className="mt-1 text-xs text-amber-800 bg-amber-50 px-2.5 py-1.5 rounded border border-amber-200">
                        <strong>Missing / Ambiguous Fields:</strong> {act.missing_or_ambiguous_fields.join(", ")}
                      </div>
                    )}
                  </li>
                ))}
              </ul>

              <div className="flex flex-col sm:flex-row gap-3">
                <input
                  type="text"
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  placeholder="Optional decision reason..."
                  className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
                <button
                  type="button"
                  onClick={() => handleDecision(a.id, "approve")}
                  className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 text-white text-sm font-medium hover:bg-emerald-700"
                >
                  <Check className="h-4 w-4" /> Approve
                </button>
                <button
                  type="button"
                  onClick={() => handleDecision(a.id, "reject")}
                  className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-lg bg-rose-600 text-white text-sm font-medium hover:bg-rose-700"
                >
                  <X className="h-4 w-4" /> Reject
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
