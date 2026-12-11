import { useEffect, useState } from "react";

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:5000";

export default function App() {
  const [health, setHealth] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);

  const checkHealth = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE_URL}/api/health`);
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      const data = await res.json();
      setHealth(data);
    } catch (err) {
      setError(err.message || "Unable to reach backend");
      setHealth(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    checkHealth();
  }, []);

  return (
    <div className="min-h-screen flex items-center justify-center p-6">
      <div className="w-full max-w-lg rounded-2xl border border-slate-800 bg-slate-900/80 p-8 shadow-xl">
        <div className="flex items-center justify-between mb-6">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-white">
              PlacePilot AI
            </h1>
            <p className="text-sm text-slate-400">
              Autonomous Campus Recruitment Workflow Agent
            </p>
          </div>
          <span className="rounded-full bg-indigo-500/15 px-3 py-1 text-xs font-medium text-indigo-300 border border-indigo-500/30">
            Phase 1
          </span>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-4 mb-6">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Backend Connectivity
            </span>
            {loading ? (
              <span className="text-xs text-amber-400">Checking...</span>
            ) : health ? (
              <span className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-400">
                <span className="h-2 w-2 rounded-full bg-emerald-400" />
                Connected
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 text-xs font-medium text-rose-400">
                <span className="h-2 w-2 rounded-full bg-rose-400" />
                Disconnected
              </span>
            )}
          </div>

          {health && (
            <pre className="mt-2 text-xs text-slate-300 overflow-x-auto">
              {JSON.stringify(health, null, 2)}
            </pre>
          )}

          {error && (
            <p className="mt-2 text-xs text-rose-300">
              Error: {error} ({API_BASE_URL}/api/health)
            </p>
          )}
        </div>

        <button
          type="button"
          onClick={checkHealth}
          className="w-full rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-medium text-white hover:bg-indigo-500 transition cursor-pointer"
        >
          Re-check Backend Health
        </button>
      </div>
    </div>
  );
}
