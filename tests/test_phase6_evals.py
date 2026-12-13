"""Phase 6 tests for the 20-case evaluation harness and /api/evals/latest endpoint."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.agents.orchestrator import run_claim_pipeline
from backend.main import app
from evals.run_evals import evaluate_all_cases


@pytest.mark.asyncio
async def test_eval_harness_passes_threshold(tmp_path: Path) -> None:
    out_file = tmp_path / "latest_scorecard.json"
    scorecard = await evaluate_all_cases(scorecard_path=out_file)

    assert scorecard["total_cases"] == 20
    assert out_file.exists()
    parsed = json.loads(out_file.read_text(encoding="utf-8"))
    assert parsed["status"] == "completed"
    assert parsed["total_cases"] == 20
    assert parsed["overall_pass_rate_pct"] >= 95.0
    assert parsed["categories"]["fraud_hitl"]["rate_pct"] == 100.0


@pytest.mark.asyncio
async def test_path_b_clause_citations_exclude_15_4_and_include_21_5(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("backend.config.Settings.local_data_dir", property(lambda self: tmp_path))
    result = await run_claim_pipeline(
        transcript="Suresh Patil Gat #118 Onion hailstorm 20 hours ago, 70% loss.",
        photo_lat=19.972,
        photo_lon=73.998,
        weather_confirmed_override=False,
        vision_match_override=True,
        persist_to_ledger=False,
    )
    cited = result["policy"].cited_clauses
    assert "15.4" not in cited
    assert "17.2" in cited
    assert "21.5" in cited


def test_evals_latest_endpoint_and_docker_files_present() -> None:
    scorecard_file = Path("evals/latest_scorecard.json")
    assert scorecard_file.exists()
    assert Path("Dockerfile").exists()
    assert Path(".dockerignore").exists()
    assert Path("README.md").exists()

    with TestClient(app) as client:
        resp = client.get("/api/evals/latest")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "completed"
        assert body["total_cases"] == 20
        assert body["overall_pass_rate_pct"] >= 95.0
