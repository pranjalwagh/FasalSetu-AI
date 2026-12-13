import React, { useState } from "react";
import {
  AlertOctagon,
  Check,
  CheckCircle2,
  Clock,
  ShieldCheck,
  UserCheck,
  XCircle,
} from "lucide-react";
import type { DashboardPayload, GateFlag, HitlQueueItem } from "../types";
import { ClusterMemoryCard } from "./ClusterMemoryCard";
import { LiveTracePanel } from "./LiveTracePanel";

interface AdjusterConsoleProps {
  dashboard: DashboardPayload | null;
  onRefreshDashboard: () => Promise<void>;
}

function getPillStyle(flag: GateFlag): { label: string; className: string } {
  if (flag.code === "weather_contradiction") {
    return {
      label: "WEATHER GAP",
      className: "bg-rose-100 text-rose-800 border border-rose-200",
    };
  }
  if (flag.code === "gps_offset_exceeded") {
    return {
      label: "GPS OFFSET",
      className: "bg-rose-100 text-rose-800 border border-rose-200",
    };
  }
  if (flag.code === "window_expired_over_72h") {
    return {
      label: "72-HR EXPIRED",
      className: "bg-amber-100 text-amber-900 border border-amber-200",
    };
  }
  return {
    label: flag.badge || `PMFBY CLAUSE ${flag.clause || "§21.5"}`,
    className: "bg-amber-100 text-amber-900 border border-amber-200",
  };
}

export const AdjusterConsole: React.FC<AdjusterConsoleProps> = ({
  dashboard,
  onRefreshDashboard,
}) => {
  const [notesByClaim, setNotesByClaim] = useState<Record<string, string>>({});
  const [busyClaimId, setBusyClaimId] = useState<string | null>(null);
  const [toastNotice, setToastNotice] = useState<string>("");

  const handleDecision = async (
    item: HitlQueueItem,
    action: "approve" | "assign_surveyor" | "reject"
  ) => {
    setBusyClaimId(item.claim_id);
    setToastNotice("");
    try {
      const note =
        notesByClaim[item.claim_id] ||
        (action === "approve"
          ? "Approved after adjuster review."
          : action === "assign_surveyor"
          ? "District field surveyor assigned for 7/12 spot check."
          : "Rejected due to GPS & weather contradiction.");

      const resp = await fetch(
        `/api/console/hitl/${encodeURIComponent(item.claim_id)}/decision`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action, note }),
        }
      );
      if (!resp.ok) {
        throw new Error(`Decision failed (${resp.status})`);
      }
      const data = await resp.json();
      setToastNotice(
        `${item.claim_id} -> ${data.status}. Notice sent: "${
          data.receipt?.vernacular_summary || ""
        }"`
      );
      await onRefreshDashboard();
    } catch (err) {
      setToastNotice(err instanceof Error ? err.message : "Failed to submit decision");
    } finally {
      setBusyClaimId(null);
    }
  };

  const hitlQueue = dashboard?.hitl_queue || [];
  const filedClaims = dashboard?.filed_claims || [];

  return (
    <div className="w-full overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-xl">
      {/* Dark Navy Enterprise Header */}
      <div className="bg-navy-900 px-6 py-4 text-white">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-5 w-5 text-emerald-400" />
              <h2 className="text-base font-bold tracking-tight">
                FasalSetu Enterprise — Adjuster &amp; HITL Console
              </h2>
            </div>
            <p className="mt-0.5 text-xs text-slate-300">
              Nashik District • Kharif/Rabi 2026 • Deterministic RiskGate Enforcement
            </p>
          </div>
          <span className="rounded-full bg-navy-800 px-3 py-1 text-xs font-medium text-emerald-300 ring-1 ring-emerald-500/30">
            Zero Silent Auto-Filing
          </span>
        </div>
      </div>

      <div className="space-y-5 p-5">
        {/* Top 4 KPI Cards */}
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="rounded-2xl border border-slate-200 bg-slate-50 p-3.5">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              Claims Today
            </div>
            <div className="mt-1 text-2xl font-extrabold text-slate-900">
              {dashboard?.claims_today ?? 0}
            </div>
          </div>

          <div className="rounded-2xl border border-emerald-200 bg-emerald-50/70 p-3.5">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-emerald-700">
              Auto-Filed
            </div>
            <div className="mt-1 text-2xl font-extrabold text-emerald-800">
              {dashboard?.auto_filed ?? 0}
            </div>
          </div>

          <div className="rounded-2xl border border-rose-200 bg-rose-50/70 p-3.5">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-rose-700">
              HITL Queue
            </div>
            <div className="mt-1 text-2xl font-extrabold text-rose-800">
              {dashboard?.hitl_queue_count ?? 0}
            </div>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-slate-50 p-3.5">
            <div className="flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              <Clock className="h-3.5 w-3.5" />
              Avg Filing Time
            </div>
            <div className="mt-1 text-2xl font-extrabold text-navy-900">
              {dashboard ? `${dashboard.avg_time_sec.toFixed(2)}s` : "0.00s"}
            </div>
          </div>
        </div>

        {/* Toast Notification for Adjuster Actions */}
        {toastNotice && (
          <div className="rounded-2xl border border-emerald-300 bg-emerald-50 px-4 py-3 text-xs text-emerald-900">
            {toastNotice}
          </div>
        )}

        {/* HITL Escalation Queue */}
        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-600">
              HITL Escalation Queue ({hitlQueue.length})
            </h3>
            {filedClaims.length > 0 && (
              <span className="text-xs font-medium text-emerald-700">
                {filedClaims.length} filed in NCIP Ledger
              </span>
            )}
          </div>

          {hitlQueue.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-slate-50 p-6 text-center text-xs text-slate-500">
              <CheckCircle2 className="mx-auto mb-1.5 h-5 w-5 text-emerald-500" />
              No pending HITL escalations. Trigger <strong>Path B: Anomaly Onion</strong> on the
              left to test governance gating.
            </div>
          ) : (
            <div className="max-h-[320px] space-y-3 overflow-y-auto pr-1">
              {hitlQueue.map((item) => (
                <div
                  key={item.claim_id}
                  className="overflow-hidden rounded-2xl border border-rose-200 bg-white shadow-sm"
                >
                {/* Soft-Red HITL Header */}
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-rose-200 bg-rose-50 px-4 py-2.5">
                  <div className="flex items-center gap-2 text-xs font-bold text-rose-900">
                    <AlertOctagon className="h-4 w-4 text-rose-600" />
                    HITL ESCALATION: Claim #{item.claim_id}
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="rounded-full bg-white px-2.5 py-0.5 text-[11px] font-bold text-rose-800 ring-1 ring-rose-200">
                      Confidence: {Math.round((item.confidence_score || 0) * 100)}%
                    </span>
                    <span className="rounded-full bg-rose-600 px-2 py-0.5 text-[10px] font-bold uppercase text-white">
                      {item.status}
                    </span>
                  </div>
                </div>

                <div className="space-y-3 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div>
                      <span className="font-bold text-slate-900">
                        {item.farmer_name || "Farmer"}
                      </span>{" "}
                      • {item.plot_number || "Plot N/A"} ({item.taluka || "Nashik"}) •{" "}
                      <span className="font-semibold">
                        {item.crop || item.enrolled_crop || "Crop"}
                      </span>{" "}
                      ({item.peril})
                    </div>
                    {item.gps_distance_km !== null && item.gps_distance_km !== undefined && (
                      <span className="font-mono text-[11px] font-semibold text-rose-700">
                        GPS Offset: {item.gps_distance_km.toFixed(1)} km
                      </span>
                    )}
                  </div>

                  {/* Pill Badges: WEATHER GAP, GPS OFFSET, PMFBY CLAUSE */}
                  <div className="flex flex-wrap gap-1.5">
                    {(item.flags || []).map((flag, idx) => {
                      const pill = getPillStyle(flag);
                      return (
                        <span
                          key={`${flag.code}-${idx}`}
                          className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-wide ${pill.className}`}
                        >
                          {pill.label}
                        </span>
                      );
                    })}
                    {(item.cited_clauses || []).slice(0, 2).map((cl) => (
                      <span
                        key={cl}
                        className="rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-wide text-amber-900"
                      >
                        PMFBY CLAUSE §{cl.replace(/^§/, "")}
                      </span>
                    ))}
                  </div>

                  {/* Flag explanations */}
                  <ul className="space-y-1 rounded-xl bg-slate-50 px-3 py-2 text-[11px] text-slate-700">
                    {(item.flags || []).map((flag, idx) => (
                      <li key={idx}>• {flag.message}</li>
                    ))}
                  </ul>

                  {/* Adjuster Note + Action Buttons */}
                  <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                    <input
                      type="text"
                      value={notesByClaim[item.claim_id] || ""}
                      onChange={(e) =>
                        setNotesByClaim((prev) => ({
                          ...prev,
                          [item.claim_id]: e.target.value,
                        }))
                      }
                      placeholder="Optional adjuster inspection note..."
                      className="flex-1 rounded-xl border border-slate-300 px-3 py-1.5 text-xs focus:border-navy-800 focus:outline-none"
                    />
                    <div className="flex flex-wrap gap-1.5">
                      <button
                        type="button"
                        disabled={busyClaimId === item.claim_id}
                        onClick={() => handleDecision(item, "approve")}
                        className="inline-flex items-center gap-1 rounded-xl bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                      >
                        <Check className="h-3.5 w-3.5" />
                        Approve
                      </button>
                      <button
                        type="button"
                        disabled={busyClaimId === item.claim_id}
                        onClick={() => handleDecision(item, "assign_surveyor")}
                        className="inline-flex items-center gap-1 rounded-xl bg-amber-500 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-600 disabled:opacity-50"
                      >
                        <UserCheck className="h-3.5 w-3.5" />
                        Assign Surveyor
                      </button>
                      <button
                        type="button"
                        disabled={busyClaimId === item.claim_id}
                        onClick={() => handleDecision(item, "reject")}
                        className="inline-flex items-center gap-1 rounded-xl bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
                      >
                        <XCircle className="h-3.5 w-3.5" />
                        Reject &amp; Notify
                      </button>
                    </div>
                  </div>
                </div>
              </div>
              ))}
            </div>
          )}
        </div>

        {/* Bottom Row (2 Equal Widgets) */}
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <LiveTracePanel spans={dashboard?.latest_trace_spans || []} />
          <ClusterMemoryCard clusters={dashboard?.taluka_clusters || []} />
        </div>
      </div>
    </div>
  );
};
