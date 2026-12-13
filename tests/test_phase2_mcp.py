"""Phase 2 tests for the 3 modular MCP servers (unit + real stdio MCP protocol)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp import ClientSession
from mcp.client.stdio import stdio_client
from PIL import Image, TiffImagePlugin

from mcp_servers import get_mcp_server_params
from mcp_servers.claims_ledger_mcp import (
    enqueue_hitl_review,
    generate_vernacular_receipt,
    submit_ncip_claim,
)
from mcp_servers.policy_registry_mcp import lookup_land_record, search_pmfby_clauses
from mcp_servers.weather_geo_mcp import check_historical_weather, verify_photo_exif_gps


def _make_jpeg_with_gps(lat: float, lon: float, timestamp: str = "2026:12:10 16:45:00") -> bytes:
    """Create an in-memory JPEG containing valid EXIF GPSInfo + DateTimeOriginal tags."""
    def _to_dms(deg: float) -> tuple[Any, Any, Any]:
        abs_deg = abs(deg)
        d = int(abs_deg)
        m_float = (abs_deg - d) * 60.0
        m = int(m_float)
        s = round((m_float - m) * 60.0 * 1000)
        return (
            TiffImagePlugin.IFDRational(d, 1),
            TiffImagePlugin.IFDRational(m, 1),
            TiffImagePlugin.IFDRational(s, 1000),
        )

    img = Image.new("RGB", (64, 64), color=(34, 139, 34))
    exif = Image.Exif()
    exif[306] = timestamp  # DateTime
    exif[36867] = timestamp  # DateTimeOriginal
    exif[0x8825] = {
        1: "N" if lat >= 0 else "S",
        2: _to_dms(lat),
        3: "E" if lon >= 0 else "W",
        4: _to_dms(lon),
    }
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def test_policy_registry_lookup_and_clauses() -> None:
    # Path A: Gat #42 (Ramesh Deshmukh, Grapes, Niphad)
    res_a = lookup_land_record(plot_number="Gat #42")
    assert res_a["policy_found"] is True
    assert res_a["farmer_name"] == "Ramesh Deshmukh"
    assert res_a["enrolled_crop"] == "Grapes"
    assert res_a["taluka"] == "Niphad"
    assert res_a["plot_lat"] == pytest.approx(20.165)

    # Alternate format: 7/12 #42
    res_a_alt = lookup_land_record(plot_number="7/12 #42")
    assert res_a_alt["policy_found"] is True
    assert res_a_alt["farmer_id"] == "FRM-MH-1001"

    # Path B: S. Patil by abbreviated name & Gat #118
    res_b_plot = lookup_land_record(plot_number="Gat #118")
    assert res_b_plot["policy_found"] is True
    assert res_b_plot["enrolled_crop"] == "Onion"
    assert res_b_plot["taluka"] == "Sinnar"

    res_b_name = lookup_land_record(farmer_name="S. Patil")
    assert res_b_name["policy_found"] is True
    assert res_b_name["plot_number"] == "Gat #118"

    # Missing Gat #999
    res_missing = lookup_land_record(plot_number="Gat #999")
    assert res_missing["policy_found"] is False

    # Clause searches
    c_hail = search_pmfby_clauses(query="hailstorm localised 72 hours", peril="hailstorm")
    assert c_hail["source"] == "local_guidelines"
    assert "17.2" in c_hail["cited_clauses"]

    c_drought = search_pmfby_clauses(query="widespread drought area approach CCE", peril="drought")
    assert "15.4" in c_drought["cited_clauses"]

    c_mismatch = search_pmfby_clauses(query="7/12 crop mismatch GPS offset")
    assert "21.5" in c_mismatch["cited_clauses"]


def test_weather_geo_exif_and_graceful_errors(tmp_path: Path) -> None:
    # Real JPEG EXIF GPS for Path A (110m from Gat #42)
    jpeg_bytes = _make_jpeg_with_gps(20.1658, 74.0054)
    img_file = tmp_path / "path_a_grapes.jpg"
    img_file.write_bytes(jpeg_bytes)

    gps_a = verify_photo_exif_gps(plot_lat=20.165, plot_lon=74.005, image_path=str(img_file))
    assert gps_a["exif_found"] is True
    assert gps_a["gps_distance_km"] is not None
    assert gps_a["gps_distance_km"] < 0.5
    assert gps_a["within_gps_threshold"] is True
    assert gps_a["exif_timestamp"] == "2026:12:10 16:45:00"

    # Path B explicit GPS coords (~14.05 km offset from Sinnar Gat #118)
    gps_b = verify_photo_exif_gps(
        plot_lat=19.845,
        plot_lon=73.998,
        photo_lat=19.972,
        photo_lon=73.998,
    )
    assert gps_b["within_gps_threshold"] is False
    assert gps_b["gps_distance_km"] > 5.0
    assert gps_b["source"] == "explicit_coords"

    # Corrupt image bytes + missing file should never crash
    corrupt_file = tmp_path / "corrupt.jpg"
    corrupt_file.write_bytes(b"not-a-real-jpeg")
    gps_corrupt = verify_photo_exif_gps(
        plot_lat=20.165,
        plot_lon=74.005,
        image_path=str(corrupt_file),
    )
    assert gps_corrupt["exif_found"] is False
    assert gps_corrupt["gps_distance_km"] is None
    assert gps_corrupt["within_gps_threshold"] is False


@pytest.mark.asyncio
async def test_check_historical_weather_fallback_and_open_meteo(monkeypatch: pytest.MonkeyPatch) -> None:
    # Simulate Open-Meteo timeout -> deterministic fallback
    class _TimeoutClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "_TimeoutClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def get(self, *args: Any, **kwargs: Any) -> Any:
            raise httpx.TimeoutException("Simulated Open-Meteo timeout")

    monkeypatch.setattr("mcp_servers.weather_geo_mcp.httpx.AsyncClient", _TimeoutClient)

    # Path A Niphad hailstorm -> confirmed
    w_a = await check_historical_weather(
        lat=20.165, lon=74.005, date_str="2026-12-10", peril="hailstorm"
    )
    assert w_a["source"] == "cached_fallback"
    assert w_a["weather_api_confirmed"] is True

    # Path B Sinnar hailstorm -> clear skies contradiction
    w_b = await check_historical_weather(
        lat=19.845, lon=73.998, date_str="2026-12-10", peril="hailstorm"
    )
    assert w_b["source"] == "cached_fallback"
    assert w_b["weather_api_confirmed"] is False
    assert w_b["precipitation_mm"] == 0.0

    # Simulate live Open-Meteo 200 response
    class _MockResponse:
        status_code = 200

        @staticmethod
        def json() -> dict[str, Any]:
            return {
                "daily": {
                    "precipitation_sum": [32.5],
                    "weather_code": [96],
                    "wind_speed_10m_max": [52.0],
                }
            }

    class _LiveClient(_TimeoutClient):
        async def get(self, *args: Any, **kwargs: Any) -> _MockResponse:
            return _MockResponse()

    monkeypatch.setattr("mcp_servers.weather_geo_mcp.httpx.AsyncClient", _LiveClient)
    w_live = await check_historical_weather(
        lat=20.165, lon=74.005, date_str="2025-12-10", peril="hailstorm"
    )
    assert w_live["source"] == "open_meteo_archive"
    assert w_live["weather_api_confirmed"] is True
    assert w_live["precipitation_mm"] == 32.5


def test_claims_ledger_and_vernacular_receipt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("backend.config.Settings.local_data_dir", property(lambda self: tmp_path))

    # Governance rejection if non-approved action passed to submit_ncip_claim
    rejected = submit_ncip_claim({"farmer_name": "Suresh Patil", "decision_action": "HITL_REVIEW"})
    assert rejected["success"] is False

    # Valid AUTO_FILE submission
    filed = submit_ncip_claim(
        {
            "farmer_id": "FRM-MH-1001",
            "farmer_name": "Ramesh Deshmukh",
            "plot_number": "Gat #42",
            "crop": "Grapes",
            "peril": "hailstorm",
            "decision_action": "AUTO_FILE",
            "confidence_score": 1.0,
        }
    )
    assert filed["success"] is True
    assert filed["status"] == "AUTO_FILED"
    assert (tmp_path / "claims_ledger.json").exists()

    # Path B HITL queue
    hitl = enqueue_hitl_review(
        claim_data={"farmer_name": "Suresh Patil", "plot_number": "Gat #118", "crop": "Onion"},
        flags=[
            {"code": "gps_offset_exceeded", "severity": "high", "message": "14.2 km offset"},
            {"code": "weather_contradiction", "severity": "high", "message": "0.0 mm rain"},
        ],
        confidence_score=0.50,
    )
    assert hitl["success"] is True
    assert hitl["status"] == "HITL_PENDING"
    assert hitl["flags_count"] == 2
    assert (tmp_path / "hitl_queue.json").exists()

    # Marathi vernacular receipt
    receipt = generate_vernacular_receipt(
        claim_id=filed["claim_id"],
        farmer_name="Ramesh Deshmukh",
        crop="Grapes",
        peril="hailstorm",
        action="AUTO_FILE",
        language="mr",
        plot_number="Gat #42",
        confidence_score=1.0,
        cited_clauses=["17.2", "21.5"],
    )
    assert receipt["claim_id"] == filed["claim_id"]
    assert "NCIP" in receipt["vernacular_summary"]
    assert receipt["tts_source"] == "local_text_only"
    assert (tmp_path / "receipts.json").exists()


@pytest.mark.asyncio
async def test_mcp_servers_stdio_protocol_end_to_end() -> None:
    """Spawn all 3 FastMCP servers over stdio using sys.executable and verify tool calls."""
    # 1. policy_registry_mcp
    async with stdio_client(get_mcp_server_params("policy_registry_mcp")) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            tool_names = {t.name for t in tools.tools}
            assert {"lookup_land_record", "search_pmfby_clauses"}.issubset(tool_names)

            res = await session.call_tool("lookup_land_record", {"plot_number": "Gat #42"})
            payload = json.loads(res.content[0].text)
            assert payload["policy_found"] is True
            assert payload["enrolled_crop"] == "Grapes"

            res_999 = await session.call_tool("lookup_land_record", {"plot_number": "Gat #999"})
            payload_999 = json.loads(res_999.content[0].text)
            assert payload_999["policy_found"] is False

    # 2. weather_geo_mcp
    async with stdio_client(get_mcp_server_params("weather_geo_mcp")) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            tool_names = {t.name for t in tools.tools}
            assert {"verify_photo_exif_gps", "check_historical_weather"}.issubset(tool_names)

            res_gps = await session.call_tool(
                "verify_photo_exif_gps",
                {
                    "plot_lat": 19.845,
                    "plot_lon": 73.998,
                    "photo_lat": 19.972,
                    "photo_lon": 73.998,
                },
            )
            gps_payload = json.loads(res_gps.content[0].text)
            assert gps_payload["within_gps_threshold"] is False
            assert gps_payload["gps_distance_km"] > 5.0

    # 3. claims_ledger_mcp
    async with stdio_client(get_mcp_server_params("claims_ledger_mcp")) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            tool_names = {t.name for t in tools.tools}
            assert {
                "submit_ncip_claim",
                "enqueue_hitl_review",
                "generate_vernacular_receipt",
            }.issubset(tool_names)

            res_guard = await session.call_tool(
                "submit_ncip_claim",
                {"claim_data": {"farmer_name": "Test", "decision_action": "HITL_REVIEW"}},
            )
            guard_payload = json.loads(res_guard.content[0].text)
            assert guard_payload["success"] is False
