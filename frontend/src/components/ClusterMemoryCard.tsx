import React from "react";
import { CloudLightning, Sparkles } from "lucide-react";
import type { TalukaCluster } from "../types";

interface ClusterMemoryCardProps {
  clusters: TalukaCluster[];
}

export const ClusterMemoryCard: React.FC<ClusterMemoryCardProps> = ({ clusters }) => {
  return (
    <div className="rounded-2xl border border-indigo-200 bg-indigo-50/90 p-4 text-indigo-950 shadow-sm">
      <div className="mb-3 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <CloudLightning className="h-4 w-4 text-indigo-700" />
          <h3 className="text-xs font-bold uppercase tracking-wider text-indigo-900">
            Taluka Memory Bank Clusters
          </h3>
        </div>
        <span className="inline-flex items-center gap-1 rounded-full bg-indigo-100 px-2 py-0.5 text-[11px] font-semibold text-indigo-800">
          <Sparkles className="h-3 w-3" />
          +12% Boost
        </span>
      </div>

      {clusters.length === 0 ? (
        <p className="py-6 text-center text-xs text-indigo-700/80">
          No regional peril clusters recorded yet.
        </p>
      ) : (
        <div className="space-y-2.5">
          {clusters.map((c, idx) => (
            <div
              key={`${c.district}-${c.taluka}-${c.peril}-${idx}`}
              className="rounded-xl border border-indigo-200/80 bg-white/90 p-3"
            >
              <div className="flex items-center justify-between gap-2">
                <div className="text-xs font-bold text-indigo-950">
                  {c.taluka} Taluka ({c.district})
                </div>
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                    c.cluster_active
                      ? "bg-emerald-100 text-emerald-800"
                      : "bg-slate-100 text-slate-600"
                  }`}
                >
                  {c.cluster_active ? "Cluster Boost Active" : "Monitoring"}
                </span>
              </div>
              <p className="mt-1 text-xs text-indigo-800">
                <span className="font-semibold">
                  {c.verified_count} verified {c.peril} claims
                </span>{" "}
                within 3–5 km radius
              </p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
