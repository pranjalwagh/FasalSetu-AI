"""Automated 20-case evaluation suite for FasalSetu AI."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.agents.capture_agent.agent import extract_claim_draft  # noqa: E402
from backend.agents.orchestrator import run_claim_pipeline  # noqa: E402


async def evaluate_all_cases(
    cases_path: Path | None = None,
    scorecard_path: Path | None = None,
) -> dict[str, Any]:
    """Run all evaluation cases and return/write the structured scorecard."""
    cases_file = cases_path or (BASE_DIR / "evals" / "eval_cases.json")
    out_file = scorecard_path or (BASE_DIR / "evals" / "latest_scorecard.json")

    cases: list[dict[str, Any]] = json.loads(cases_file.read_text(encoding="utf-8"))
    results: list[dict[str, Any]] = []

    category_stats: dict[str, dict[str, Any]] = {
        "vernacular_extraction": {"passed": 0, "total": 0, "rate_pct": 0.0},
        "policy_logic": {"passed": 0, "total": 0, "rate_pct": 0.0},
        "fraud_hitl": {"passed": 0, "total": 0, "rate_pct": 0.0},
    }

    for case in cases:
        t0 = time.perf_counter()
        case_id = case["id"]
        category = case["category"]
        lang_hint = case.get("language")
        transcript = case["input"]
        photo_gps = case.get("photo_gps")
        photo_lat = float(photo_gps[0]) if photo_gps else None
        photo_lon = float(photo_gps[1]) if photo_gps else None

        draft = await extract_claim_draft(transcript=transcript, language_hint=lang_hint)
        # Apply fixture hours_since_loss when provided (keeps relative phrase checks deterministic)
        if case.get("hours_since_loss") is not None and draft.hours_since_loss is None:
            draft.hours_since_loss = float(case["hours_since_loss"])

        reasons: list[str] = []

        if case.get("expected_missing_slots"):
            actual_action = "FOLLOWUP_REQUIRED" if draft.missing_fields else "COMPLETE"
            cited_clauses: list[str] = []
            flags: list[str] = []
        else:
            run_out = await run_claim_pipeline(
                draft=draft,
                photo_lat=photo_lat,
                photo_lon=photo_lon,
                weather_confirmed_override=case.get("weather_confirmed"),
                vision_match_override=case.get("vision_match"),
                persist_to_ledger=False,
            )
            decision = run_out["decision"]
            policy = run_out["policy"]
            actual_action = decision.action
            cited_clauses = list(policy.cited_clauses)
            flags = [str(f.get("code", "")) for f in decision.flags]
            flag_clauses = [str(f.get("clause", "")).lstrip("§") for f in decision.flags]
            cited_clauses = list(dict.fromkeys(cited_clauses + [c for c in flag_clauses if c]))

        if "expected_crop" in case and draft.crop.lower() != case["expected_crop"].lower():
            reasons.append(f"crop mismatch: expected {case['expected_crop']}, got {draft.crop!r}")
        if "expected_plot" in case and draft.plot_number.lower() != case["expected_plot"].lower():
            reasons.append(f"plot mismatch: expected {case['expected_plot']}, got {draft.plot_number!r}")
        if "expected_peril" in case and draft.peril.lower() != case["expected_peril"].lower():
            reasons.append(f"peril mismatch: expected {case['expected_peril']}, got {draft.peril!r}")
        if "expected_clause" in case and case["expected_clause"] not in cited_clauses:
            reasons.append(f"clause {case['expected_clause']} not cited (got {cited_clauses})")
        if "expected_flag" in case and case["expected_flag"] not in flags:
            reasons.append(f"flag {case['expected_flag']} missing (got {flags})")
        if actual_action != case["expected_action"]:
            reasons.append(f"action mismatch: expected {case['expected_action']}, got {actual_action}")

        passed = len(reasons) == 0
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        if category in category_stats:
            category_stats[category]["total"] += 1
            if passed:
                category_stats[category]["passed"] += 1

        results.append(
            {
                "id": case_id,
                "category": category,
                "passed": passed,
                "expected_action": case["expected_action"],
                "actual_action": actual_action,
                "cited_clauses": cited_clauses,
                "flags": flags,
                "latency_ms": latency_ms,
                "reason": "; ".join(reasons) if reasons else "OK",
            }
        )

    for cat_data in category_stats.values():
        total = cat_data["total"]
        cat_data["rate_pct"] = round((cat_data["passed"] / total) * 100.0, 2) if total else 0.0

    total_cases = len(results)
    passed_cases = sum(1 for r in results if r["passed"])
    overall_rate = round((passed_cases / total_cases) * 100.0, 2) if total_cases else 0.0
    avg_latency_ms = round(
        sum(r["latency_ms"] for r in results) / total_cases, 2
    ) if total_cases else 0.0

    scorecard = {
        "status": "completed",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_cases": total_cases,
        "cases": total_cases,
        "passed_cases": passed_cases,
        "overall_pass_rate_pct": overall_rate,
        "avg_latency_ms": avg_latency_ms,
        "categories": category_stats,
        "results": results,
    }

    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(scorecard, indent=2), encoding="utf-8")
    return scorecard


def print_scorecard(scorecard: dict[str, Any]) -> None:
    """Print a clean CLI evaluation scorecard table."""
    print("\n=== FasalSetu AI — 20-Case Automated Evaluation Scorecard ===")
    print(f"{'ID':<9} {'Category':<23} {'Expected':<20} {'Actual':<20} {'ms':>7} {'Status':<6}")
    print("-" * 92)
    for r in scorecard["results"]:
        status = "PASS" if r["passed"] else "FAIL"
        print(
            f"{r['id']:<9} {r['category']:<23} {r['expected_action']:<20} "
            f"{r['actual_action']:<20} {r['latency_ms']:>7.1f} {status:<6}"
        )
        if not r["passed"]:
            print(f"          -> {r['reason']}")
    print("-" * 92)
    cats = scorecard["categories"]
    print(
        f"Vernacular Extraction Accuracy : {cats['vernacular_extraction']['passed']}/"
        f"{cats['vernacular_extraction']['total']} ({cats['vernacular_extraction']['rate_pct']:.1f}%)"
    )
    print(
        f"PMFBY Policy & Clause Precision: {cats['policy_logic']['passed']}/"
        f"{cats['policy_logic']['total']} ({cats['policy_logic']['rate_pct']:.1f}%)"
    )
    print(
        f"Fraud & Guardrail Catch Rate   : {cats['fraud_hitl']['passed']}/"
        f"{cats['fraud_hitl']['total']} ({cats['fraud_hitl']['rate_pct']:.1f}%)"
    )
    print(
        f"Overall Pass Rate              : {scorecard['passed_cases']}/"
        f"{scorecard['total_cases']} ({scorecard['overall_pass_rate_pct']:.1f}%) "
        f"| Avg Latency: {scorecard['avg_latency_ms']:.2f} ms"
    )


def main() -> int:
    scorecard = asyncio.run(evaluate_all_cases())
    print_scorecard(scorecard)
    return 0 if scorecard["overall_pass_rate_pct"] >= 95.0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
