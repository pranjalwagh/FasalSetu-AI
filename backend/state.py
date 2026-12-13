"""Local state, demo seeding, run metrics, and HITL/ledger helpers for FastAPI."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from backend.config import get_settings
from backend.core.memory_bank import MemoryBank

logger = logging.getLogger(__name__)


def _read_json_list(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception as exc:
        logger.warning("Failed reading %s: %s", path, exc)
        return []


def _write_json_list(path: Path, items: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")


def seed_demo_state() -> list[dict[str, Any]]:
    """Ensure the 3 pre-verified Niphad Taluka hailstorm claims exist in MemoryBank."""
    bank = MemoryBank()
    existing = bank.query_cluster(peril="hailstorm", lat=20.165, lon=74.005, taluka="Niphad")
    if existing.get("count", 0) >= 3:
        return existing.get("claims", [])
    return bank.seed_demo_clusters()


def reset_demo_state() -> list[dict[str, Any]]:
    """Clear local demo queues/ledger/metrics and re-seed 3 Niphad Taluka hailstorm claims."""
    data_dir = get_settings().local_data_dir
    for filename in (
        "claims_ledger.json",
        "hitl_queue.json",
        "receipts.json",
        "run_metrics.json",
        "memory_bank.json",
    ):
        target = data_dir / filename
        if target.exists():
            target.unlink()
    return MemoryBank().seed_demo_clusters()


def record_run_metric(
    claim_id: Optional[str],
    action: str,
    trace_spans: list[dict[str, Any]],
) -> None:
    """Persist per-claim OpenTelemetry stage timings for dashboard KPIs and LiveTracePanel."""
    data_dir = get_settings().local_data_dir
    metrics_path = data_dir / "run_metrics.json"
    metrics = _read_json_list(metrics_path)
    total_ms = round(sum(float(s.get("duration_ms", 0.0)) for s in trace_spans), 2)
    metrics.append(
        {
            "claim_id": claim_id,
            "action": action,
            "total_ms": total_ms,
            "trace_spans": trace_spans,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    )
    _write_json_list(metrics_path, metrics)


def read_claims_ledger() -> list[dict[str, Any]]:
    data_dir = get_settings().local_data_dir
    return _read_json_list(data_dir / "claims_ledger.json")


def read_hitl_queue() -> list[dict[str, Any]]:
    data_dir = get_settings().local_data_dir
    return _read_json_list(data_dir / "hitl_queue.json")


def update_hitl_item(
    claim_id: str,
    new_status: str,
    note: str = "",
) -> Optional[dict[str, Any]]:
    """Update a HITL queue item by claim_id and persist to local JSON."""
    data_dir = get_settings().local_data_dir
    queue_path = data_dir / "hitl_queue.json"
    items = _read_json_list(queue_path)
    updated: Optional[dict[str, Any]] = None
    now = datetime.now(timezone.utc).isoformat()

    for item in items:
        if item.get("claim_id") == claim_id:
            item["status"] = new_status
            item["adjuster_note"] = note
            item["updated_at"] = now
            updated = item
            break

    if updated is not None:
        _write_json_list(queue_path, items)
    return updated


def get_dashboard_payload() -> dict[str, Any]:
    """Build KPIs, active HITL queue, filed claims, taluka clusters, and latest trace spans."""
    data_dir = get_settings().local_data_dir
    filed_claims = read_claims_ledger()
    all_hitl = read_hitl_queue()
    active_hitl = [
        item for item in all_hitl if item.get("status") in {"HITL_PENDING", "SURVEYOR_ASSIGNED"}
    ]
    metrics = _read_json_list(data_dir / "run_metrics.json")

    auto_filed_count = sum(1 for c in filed_claims if c.get("status") == "AUTO_FILED")
    # Total active/processed claims without double-counting approved HITL items now in ledger
    filed_ids = {c.get("claim_id") for c in filed_claims}
    remaining_hitl_ids = {
        h.get("claim_id") for h in all_hitl if h.get("claim_id") not in filed_ids
    }
    claims_today = len(filed_ids) + len(remaining_hitl_ids)

    avg_time_sec = 0.0
    latest_trace_spans: list[dict[str, Any]] = []
    if metrics:
        avg_ms = sum(float(m.get("total_ms", 0.0)) for m in metrics) / len(metrics)
        avg_time_sec = round(avg_ms / 1000.0, 2)
        latest_trace_spans = metrics[-1].get("trace_spans", [])

    return {
        "claims_today": claims_today,
        "auto_filed": auto_filed_count,
        "hitl_queue_count": len(active_hitl),
        "avg_time_sec": avg_time_sec,
        "hitl_queue": list(reversed(active_hitl)),
        "hitl_history": list(reversed(all_hitl)),
        "filed_claims": list(reversed(filed_claims)),
        "taluka_clusters": MemoryBank().get_clusters_summary(),
        "latest_trace_spans": latest_trace_spans,
    }
