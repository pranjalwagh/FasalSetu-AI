import React from "react";
import { Activity } from "lucide-react";
import type { TraceSpan } from "../types";

interface LiveTracePanelProps {
  spans: TraceSpan[];
}

const STAGE_COLORS: Record<string, string> = {
  capture: "bg-sky-400",
  policy_rag: "bg-indigo-400",
  evidence_vision_weather: "bg-emerald-400",
  risk_gate: "bg-amber-400",
  filing: "bg-violet-400",
};

const STAGE_LABELS: Record<string, string> = {
  capture: "Capture / Slot Extract",
  policy_rag: "Policy & Clause RAG",
  evidence_vision_weather: "Vision + EXIF + Weather",
  risk_gate: "Deterministic RiskGate",
  filing: "Gated Dispatch & Receipt",
};

export const LiveTracePanel: React.FC<LiveTracePanelProps> = ({ spans }) => {
  const maxMs = Math.max(
    1,
    ...spans.map((s) => Math.max(0.1, Number(s.duration_ms || 0)))
  );
  const totalMs = spans.reduce((acc, s) => acc + Number(s.duration_ms || 0), 0);

  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-900 p-4 text-slate-100 shadow-sm">
      <div className="mb-3 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Activity className="h-4 w-4 text-emerald-400" />
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
            OpenTelemetry Live Trace
          </h3>
        </div>
        <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[11px] font-medium text-emerald-300">
          {spans.length > 0 ? `${totalMs.toFixed(1)} ms total` : "Awaiting run"}
        </span>
      </div>

      {spans.length === 0 ? (
        <p className="py-6 text-center text-xs text-slate-400">
          Submit a claim on the left to inspect stage-by-stage OpenTelemetry spans.
        </p>
      ) : (
        <div className="space-y-2.5">
          {spans.map((span, idx) => {
            const widthPct = Math.max(
              8,
              Math.min(100, (Number(span.duration_ms || 0) / maxMs) * 100)
            );
            const barColor =
              span.status === "error"
                ? "bg-rose-500"
                : span.status === "flagged"
                ? "bg-amber-400"
                : STAGE_COLORS[span.stage] || "bg-cyan-400";
            const label = STAGE_LABELS[span.stage] || span.stage;
            const formattedDur =
              span.duration_ms >= 1000
                ? `${(span.duration_ms / 1000).toFixed(2)}s`
                : `${span.duration_ms.toFixed(1)} ms`;

            return (
              <div key={`${span.stage}-${idx}`} className="space-y-1">
                <div className="flex items-center justify-between text-[11px]">
                  <span className="font-medium text-slate-200">{label}</span>
                  <span className="font-mono text-slate-300">{formattedDur}</span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800">
                  <div
                    style={{ width: `${widthPct}%` }}
                    className={`h-full rounded-full transition-all duration-300 ${barColor}`}
                  />
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
