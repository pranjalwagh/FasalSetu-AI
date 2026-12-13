import { useCallback, useEffect, useState } from "react";
import { BarChart3, CheckCircle2, RotateCcw, Sprout, X, XCircle } from "lucide-react";
import { AdjusterConsole } from "./components/AdjusterConsole";
import { FarmerFieldApp } from "./components/FarmerFieldApp";
import type {
  DashboardPayload,
  EvalScorecard,
  HealthResponse,
  VerifyClaimResponse,
} from "./types";

type ViewMode = "split" | "farmer" | "adjuster";

export function App() {
  const [viewMode, setViewMode] = useState<ViewMode>("split");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<boolean>(false);
  const [dashboard, setDashboard] = useState<DashboardPayload | null>(null);
  const [isResetting, setIsResetting] = useState<boolean>(false);
  const [resetSignal, setResetSignal] = useState<number>(0);
  const [evalModalOpen, setEvalModalOpen] = useState<boolean>(false);
  const [evalData, setEvalData] = useState<EvalScorecard | null>(null);
  const [evalLoading, setEvalLoading] = useState<boolean>(false);

  const fetchHealth = useCallback(async () => {
    try {
      const resp = await fetch("/api/health");
      if (!resp.ok) throw new Error("unhealthy");
      const data: HealthResponse = await resp.json();
      setHealth(data);
      setHealthError(false);
    } catch {
      setHealthError(true);
    }
  }, []);

  const fetchDashboard = useCallback(async () => {
    try {
      const resp = await fetch("/api/console/dashboard");
      if (!resp.ok) return;
      const data: DashboardPayload = await resp.json();
      setDashboard(data);
    } catch {
      // handled via health badge
    }
  }, []);

  useEffect(() => {
    fetchHealth();
    fetchDashboard();
  }, [fetchHealth, fetchDashboard]);

  const handleClaimProcessed = async (result: VerifyClaimResponse) => {
    await fetchDashboard();
    // Ensure LiveTracePanel shows latest trace spans immediately even for guardrail blocks
    if (result.trace_spans?.length) {
      setDashboard((prev) =>
        prev
          ? { ...prev, latest_trace_spans: result.trace_spans }
          : prev
      );
    }
  };

  const handleResetDemo = async () => {
    setIsResetting(true);
    try {
      await fetch("/api/demo/reset", { method: "POST" });
      setResetSignal((n) => n + 1);
      await fetchDashboard();
    } finally {
      setIsResetting(false);
    }
  };

  const handleOpenEvalModal = async () => {
    setEvalModalOpen(true);
    setEvalLoading(true);
    try {
      const resp = await fetch("/api/evals/latest");
      if (resp.ok) {
        const data: EvalScorecard = await resp.json();
        setEvalData(data);
      }
    } finally {
      setEvalLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-100 text-slate-900">
      {/* Top Navigation Bar */}
      <header className="sticky top-0 z-20 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-navy-900 text-emerald-400 shadow-sm">
              <Sprout className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-extrabold tracking-tight text-navy-900">
                FasalSetu AI
              </h1>
              <p className="text-[11px] text-slate-500">
                PMFBY Voice-First Field Claims &amp; Governance Platform
              </p>
            </div>
          </div>

          {/* View Switcher */}
          <div className="flex rounded-xl bg-slate-100 p-1 text-xs font-semibold">
            {(
              [
                { id: "split", label: "Split View" },
                { id: "farmer", label: "Farmer Field App" },
                { id: "adjuster", label: "Adjuster Console" },
              ] as { id: ViewMode; label: string }[]
            ).map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setViewMode(tab.id)}
                className={`rounded-lg px-3 py-1.5 transition ${
                  viewMode === tab.id
                    ? "bg-navy-900 text-white shadow-sm"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          {/* Status Badge + Reset Demo */}
          <div className="flex items-center gap-2.5">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold ${
                healthError
                  ? "bg-rose-100 text-rose-800"
                  : health
                  ? "bg-emerald-100 text-emerald-800"
                  : "bg-slate-100 text-slate-600"
              }`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  healthError
                    ? "bg-rose-500"
                    : health
                    ? "bg-emerald-500"
                    : "bg-slate-400"
                }`}
              />
              {healthError
                ? "Backend Offline"
                : health
                ? `Online • ${health.use_local_emulator ? "Local Emulator" : "Vertex Live"}`
                : "Connecting..."}
            </span>

            <button
              type="button"
              onClick={handleOpenEvalModal}
              className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-800 shadow-sm hover:bg-indigo-100"
            >
              <BarChart3 className="h-3.5 w-3.5" />
              Eval Scorecard
            </button>

            <button
              type="button"
              disabled={isResetting}
              onClick={handleResetDemo}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 shadow-sm hover:bg-slate-50 disabled:opacity-50"
            >
              <RotateCcw className={`h-3.5 w-3.5 ${isResetting ? "animate-spin" : ""}`} />
              Reset Demo
            </button>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="mx-auto max-w-[1440px] p-4 sm:p-6">
        {viewMode === "split" ? (
          <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-12">
            <div className="xl:col-span-5">
              <FarmerFieldApp
                onClaimProcessed={handleClaimProcessed}
                resetSignal={resetSignal}
              />
            </div>
            <div className="xl:col-span-7">
              <AdjusterConsole
                dashboard={dashboard}
                onRefreshDashboard={fetchDashboard}
              />
            </div>
          </div>
        ) : viewMode === "farmer" ? (
          <div className="py-2">
            <FarmerFieldApp
              onClaimProcessed={handleClaimProcessed}
              resetSignal={resetSignal}
            />
          </div>
        ) : (
          <div className="mx-auto max-w-5xl py-2">
            <AdjusterConsole
              dashboard={dashboard}
              onRefreshDashboard={fetchDashboard}
            />
          </div>
        )}
      </main>

      {/* 20-Case Eval Scorecard Modal */}
      {evalModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-sm">
          <div className="max-h-[85vh] w-full max-w-3xl overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-2xl">
            <div className="flex items-center justify-between bg-navy-900 px-5 py-4 text-white">
              <div className="flex items-center gap-2">
                <BarChart3 className="h-5 w-5 text-emerald-400" />
                <div>
                  <h3 className="text-sm font-bold">
                    20-Case Automated Evaluation Scorecard
                  </h3>
                  <p className="text-[11px] text-slate-300">
                    Vernacular Extraction • PMFBY Policy Logic • Fraud &amp; Guardrail Catch Rate
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setEvalModalOpen(false)}
                className="rounded-lg p-1 text-slate-300 hover:bg-navy-800 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="max-h-[70vh] space-y-4 overflow-y-auto p-5">
              {evalLoading ? (
                <p className="py-8 text-center text-xs text-slate-500">
                  Loading evaluation scorecard...
                </p>
              ) : !evalData || evalData.status === "not_run" ? (
                <div className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-900">
                  Evaluation harness has not been run yet. Execute{" "}
                  <code className="font-mono font-semibold">python evals/run_evals.py</code> to
                  generate <code className="font-mono">evals/latest_scorecard.json</code>.
                </div>
              ) : (
                <>
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3">
                      <div className="text-[11px] font-semibold text-emerald-700">
                        Overall Pass
                      </div>
                      <div className="mt-1 text-xl font-extrabold text-emerald-900">
                        {evalData.overall_pass_rate_pct?.toFixed(1)}%
                      </div>
                      <div className="text-[11px] text-emerald-700">
                        {evalData.passed_cases}/{evalData.total_cases} cases
                      </div>
                    </div>
                    <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                      <div className="text-[11px] font-semibold text-slate-500">
                        Vernacular Slots
                      </div>
                      <div className="mt-1 text-xl font-extrabold text-slate-900">
                        {evalData.categories?.vernacular_extraction?.rate_pct.toFixed(1)}%
                      </div>
                      <div className="text-[11px] text-slate-500">
                        {evalData.categories?.vernacular_extraction?.passed}/
                        {evalData.categories?.vernacular_extraction?.total} cases
                      </div>
                    </div>
                    <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                      <div className="text-[11px] font-semibold text-slate-500">
                        Policy &amp; Clauses
                      </div>
                      <div className="mt-1 text-xl font-extrabold text-slate-900">
                        {evalData.categories?.policy_logic?.rate_pct.toFixed(1)}%
                      </div>
                      <div className="text-[11px] text-slate-500">
                        {evalData.categories?.policy_logic?.passed}/
                        {evalData.categories?.policy_logic?.total} cases
                      </div>
                    </div>
                    <div className="rounded-xl border border-indigo-200 bg-indigo-50 p-3">
                      <div className="text-[11px] font-semibold text-indigo-700">
                        Fraud / HITL Catch
                      </div>
                      <div className="mt-1 text-xl font-extrabold text-indigo-900">
                        {evalData.categories?.fraud_hitl?.rate_pct.toFixed(1)}%
                      </div>
                      <div className="text-[11px] text-indigo-700">
                        Avg {evalData.avg_latency_ms?.toFixed(1)} ms/case
                      </div>
                    </div>
                  </div>

                  {evalData.results && evalData.results.length > 0 && (
                    <div className="overflow-hidden rounded-xl border border-slate-200">
                      <table className="w-full text-left text-xs">
                        <thead className="bg-slate-50 text-[11px] font-semibold uppercase text-slate-500">
                          <tr>
                            <th className="px-3 py-2">ID</th>
                            <th className="px-3 py-2">Category</th>
                            <th className="px-3 py-2">Expected</th>
                            <th className="px-3 py-2">Actual</th>
                            <th className="px-3 py-2 text-right">Status</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {evalData.results.map((r) => (
                            <tr key={r.id} className="hover:bg-slate-50">
                              <td className="px-3 py-1.5 font-mono font-semibold text-slate-800">
                                {r.id}
                              </td>
                              <td className="px-3 py-1.5 text-slate-600">{r.category}</td>
                              <td className="px-3 py-1.5 font-mono text-[11px] text-slate-700">
                                {r.expected_action}
                              </td>
                              <td className="px-3 py-1.5 font-mono text-[11px] text-slate-700">
                                {r.actual_action}
                              </td>
                              <td className="px-3 py-1.5 text-right">
                                {r.passed ? (
                                  <span className="inline-flex items-center gap-1 font-semibold text-emerald-700">
                                    <CheckCircle2 className="h-3.5 w-3.5" />
                                    PASS
                                  </span>
                                ) : (
                                  <span className="inline-flex items-center gap-1 font-semibold text-rose-700">
                                    <XCircle className="h-3.5 w-3.5" />
                                    FAIL
                                  </span>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default App;
