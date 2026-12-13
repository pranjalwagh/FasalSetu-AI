"""Unified async orchestration entrypoint for FasalSetu AI multi-agent verification."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any, Optional

from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from backend.agents.capture_agent.agent import (
    compute_iso_loss_date,
    compute_missing_fields,
    extract_claim_draft,
    normalize_plot_number,
)
from backend.agents.verification_pipeline.agent import (
    compute_policy_result_from_tools,
    inspect_crop_damage_photo,
    parallel_verification_agent,
)
from backend.config import get_settings
from backend.core.guardrails import ModelArmorGuardrail
from backend.core.memory_bank import MemoryBank
from backend.core.risk_gate import RiskGate
from backend.core.telemetry import TraceCollector
from backend.schemas import (
    ClaimDraft,
    EvidenceResult,
    GateDecision,
    PolicyResult,
)
from mcp_servers.claims_ledger_mcp import (
    enqueue_hitl_review,
    generate_vernacular_receipt,
    submit_ncip_claim,
)
from mcp_servers.policy_registry_mcp import lookup_land_record, search_pmfby_clauses
from mcp_servers.weather_geo_mcp import check_historical_weather, verify_photo_exif_gps

logger = logging.getLogger(__name__)


def _parse_json_obj(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            if cleaned.startswith("json"):
                cleaned = cleaned[4:].strip()
        try:
            parsed = json.loads(cleaned)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return {}


async def _run_adk_parallel_verification(
    draft: ClaimDraft,
    image_path: str = "",
    image_base64: str = "",
    photo_lat: Optional[float] = None,
    photo_lon: Optional[float] = None,
) -> dict[str, Any]:
    """Run ONLY parallel_verification_agent via ADK Runner (no RiskGateDispatchAgent duplicate writes)."""
    session_service = InMemorySessionService()
    session_id = f"sess-{uuid.uuid4().hex[:8]}"
    user_id = draft.farmer_id or "farmer-live"
    incident_date = compute_iso_loss_date(draft.hours_since_loss, draft.loss_date)

    await session_service.create_session(
        app_name="fasalsetu_ai",
        user_id=user_id,
        session_id=session_id,
        state={
            "claim_draft": draft.model_dump(),
            "incident_date": incident_date,
            "image_path": image_path,
            "image_base64": image_base64,
            "photo_lat": photo_lat,
            "photo_lon": photo_lon,
            "skip_dispatch": True,
        },
    )
    runner = Runner(
        app_name="fasalsetu_ai",
        agent=parallel_verification_agent,
        session_service=session_service,
    )
    coords_text = (
        f"photo_lat={photo_lat}, photo_lon={photo_lon}"
        if photo_lat is not None and photo_lon is not None
        else "photo_lat=None, photo_lon=None"
    )
    user_msg = types.Content(
        role="user",
        parts=[
            types.Part.from_text(
                text=(
                    "Verify this PMFBY claim using the exact normalized values below (do NOT invent dates or coordinates):\n"
                    f"- farmer_name: {draft.farmer_name or 'Unknown'}\n"
                    f"- plot_number: {draft.plot_number or 'Unknown'}\n"
                    f"- crop: {draft.crop or 'Unknown'}\n"
                    f"- peril: {draft.peril}\n"
                    f"- hours_since_loss: {draft.hours_since_loss}\n"
                    f"- incident_date: {incident_date}\n"
                    f"- {coords_text}\n"
                    f"- image_path: {image_path or 'none'}\n"
                    f"- claim_draft_json: {draft.model_dump_json()}"
                )
            )
        ],
    )

    tool_outputs: dict[str, dict[str, Any]] = {}
    async for event in runner.run_async(
        user_id=user_id,
        session_id=session_id,
        new_message=user_msg,
    ):
        if event.content and event.content.parts:
            for part in event.content.parts:
                fn_resp = getattr(part, "function_response", None)
                if fn_resp and getattr(fn_resp, "name", None):
                    resp_val = getattr(fn_resp, "response", None)
                    if isinstance(resp_val, dict):
                        tool_outputs[fn_resp.name] = resp_val
                    elif isinstance(resp_val, str):
                        tool_outputs[fn_resp.name] = _parse_json_obj(resp_val)

    final_session = await session_service.get_session(
        app_name="fasalsetu_ai",
        user_id=user_id,
        session_id=session_id,
    )
    state = final_session.state if final_session else {}
    return {
        "policy_state": _parse_json_obj(state.get("policy_result")),
        "evidence_state": _parse_json_obj(state.get("evidence_result")),
        "tool_outputs": tool_outputs,
    }


async def run_claim_pipeline(
    draft: Optional[ClaimDraft] = None,
    transcript: Optional[str] = None,
    language_hint: Optional[str] = None,
    image_path: str = "",
    image_base64: str = "",
    photo_lat: Optional[float] = None,
    photo_lon: Optional[float] = None,
    weather_confirmed_override: Optional[bool] = None,
    vision_match_override: Optional[bool] = None,
    draft_overrides: Optional[dict[str, Any]] = None,
    persist_to_ledger: bool = True,
    use_adk_runner: Optional[bool] = None,
) -> dict[str, Any]:
    """Run full verification pipeline and return draft, policy, evidence, and GateDecision."""
    settings = get_settings()
    trace = TraceCollector()

    # 1. Capture / slot extraction stage (reuse populated draft to avoid redundant LLM calls)
    with trace.span("capture"):
        if draft is not None and (
            draft.crop and draft.plot_number and draft.peril and draft.hours_since_loss is not None
        ):
            resolved_draft = draft.model_copy()
        elif draft is not None and draft.transcript:
            resolved_draft = await extract_claim_draft(
                transcript=draft.transcript,
                language_hint=language_hint or draft.language,
                overrides=draft_overrides,
            )
        else:
            resolved_draft = await extract_claim_draft(
                transcript=transcript or "",
                language_hint=language_hint,
                overrides=draft_overrides,
            )
        resolved_draft.plot_number = normalize_plot_number(resolved_draft.plot_number)
        resolved_draft.loss_date = compute_iso_loss_date(
            resolved_draft.hours_since_loss,
            resolved_draft.loss_date,
        )
        resolved_draft.missing_fields = compute_missing_fields(resolved_draft)

    # 2. Model Armor / local guardrail check BEFORE any MCP tool or LLM verification
    guard = ModelArmorGuardrail().inspect(resolved_draft.transcript)
    if not guard.allowed:
        with trace.span("risk_gate", {"blocked": True}):
            blocked_decision = RiskGate().evaluate(
                draft=resolved_draft,
                policy=PolicyResult(),
                evidence=EvidenceResult(),
                guardrail_result=guard,
            )
            blocked_decision.claim_id = f"PMFBY-BLK-{uuid.uuid4().hex[:4].upper()}"
        with trace.span("filing", {"action": "BLOCKED_GUARDRAIL"}):
            receipt = generate_vernacular_receipt(
                claim_id=blocked_decision.claim_id,
                farmer_name=resolved_draft.farmer_name or "Farmer",
                crop=resolved_draft.crop or "Crop",
                peril=resolved_draft.peril,
                action="BLOCKED_GUARDRAIL",
                language=resolved_draft.language,
                plot_number=resolved_draft.plot_number,
                confidence_score=0.0,
                flags=blocked_decision.flags,
            )
            blocked_decision.vernacular_summary = receipt["vernacular_summary"]
            blocked_decision.audio_base64 = receipt.get("audio_base64")
        blocked_decision.trace_spans = trace.to_summary()
        return {
            "draft": resolved_draft,
            "policy": PolicyResult(),
            "evidence": EvidenceResult(),
            "decision": blocked_decision,
        }

    # 3. Optional live ADK parallel_verification_agent execution when Vertex AI is enabled
    should_use_adk = (not settings.USE_LOCAL_EMULATOR) if use_adk_runner is None else use_adk_runner
    adk_tool_outputs: dict[str, dict[str, Any]] = {}
    if should_use_adk:
        try:
            with trace.span("adk_parallel_verification"):
                adk_out = await _run_adk_parallel_verification(
                    draft=resolved_draft,
                    image_path=image_path,
                    image_base64=image_base64,
                    photo_lat=photo_lat,
                    photo_lon=photo_lon,
                )
                adk_tool_outputs = adk_out.get("tool_outputs", {})
        except Exception as exc:
            logger.warning("ADK ParallelAgent fallback to deterministic MCP orchestration: %s", exc)

    # 4. Authoritative Policy + Vision/EXIF/Weather verification (reusing ADK tool outputs if present)
    async def _run_policy_stage() -> PolicyResult:
        t0 = time.perf_counter()
        land_rec = adk_tool_outputs.get("lookup_land_record")
        if not land_rec or "policy_found" not in land_rec:
            land_rec = await asyncio.to_thread(
                lookup_land_record,
                plot_number=resolved_draft.plot_number,
                farmer_name=resolved_draft.farmer_name,
                farmer_id=resolved_draft.farmer_id,
            )
        clauses = adk_tool_outputs.get("search_pmfby_clauses")
        if not clauses or "cited_clauses" not in clauses:
            clause_query = f"{resolved_draft.peril} {resolved_draft.crop} {resolved_draft.plot_number}"
            clauses = await asyncio.to_thread(
                search_pmfby_clauses,
                query=clause_query,
                peril=resolved_draft.peril,
                top_k=3,
            )
        policy_res = compute_policy_result_from_tools(resolved_draft, land_rec, clauses)
        trace.add_recorded_span(
            "policy_rag",
            duration_ms=(time.perf_counter() - t0) * 1000.0,
            status="ok" if policy_res.policy_found else "flagged",
            attributes={"cited_clauses": ",".join(policy_res.cited_clauses)},
        )
        return policy_res

    async def _run_vision_stage() -> tuple[dict[str, Any], float]:
        t0 = time.perf_counter()
        cached_vision = adk_tool_outputs.get("inspect_crop_damage_photo")
        if vision_match_override is None and cached_vision and "vision_peril_match" in cached_vision:
            return cached_vision, (time.perf_counter() - t0)
        res = await asyncio.to_thread(
            inspect_crop_damage_photo,
            crop=resolved_draft.crop,
            peril=resolved_draft.peril,
            image_path=image_path,
            image_base64=image_base64,
            vision_match_override=vision_match_override,
        )
        return res, (time.perf_counter() - t0)

    policy_result, (vision_res, vision_elapsed) = await asyncio.gather(
        _run_policy_stage(),
        _run_vision_stage(),
    )

    # GPS distance & weather check use exact plot coordinates from policy_result + exact incident_date
    t_ev = time.perf_counter()
    if policy_result.policy_found:
        cached_gps = adk_tool_outputs.get("verify_photo_exif_gps")
        if cached_gps and "gps_distance_km" in cached_gps and (
            photo_lat is None or cached_gps.get("photo_lat") == photo_lat
        ):
            async def _cached_gps_task() -> dict[str, Any]:
                return cached_gps
            gps_task = _cached_gps_task()
        else:
            gps_task = asyncio.to_thread(
                verify_photo_exif_gps,
                plot_lat=policy_result.plot_lat,
                plot_lon=policy_result.plot_lon,
                image_path=image_path,
                image_base64=image_base64,
                photo_lat=photo_lat,
                photo_lon=photo_lon,
            )

        if weather_confirmed_override is not None:
            async def _override_weather() -> dict[str, Any]:
                confirmed = bool(weather_confirmed_override)
                return {
                    "weather_api_confirmed": confirmed,
                    "weather_summary": (
                        f"Weather telemetry confirmed {resolved_draft.peril}."
                        if confirmed
                        else f"Clear skies / weather telemetry contradicts {resolved_draft.peril}."
                    ),
                }
            weather_task = _override_weather()
        else:
            cached_weather = adk_tool_outputs.get("check_historical_weather")
            if cached_weather and cached_weather.get("date") == resolved_draft.loss_date:
                async def _cached_weather_task() -> dict[str, Any]:
                    return cached_weather
                weather_task = _cached_weather_task()
            else:
                weather_task = check_historical_weather(
                    lat=policy_result.plot_lat,
                    lon=policy_result.plot_lon,
                    date_str=resolved_draft.loss_date,
                    peril=resolved_draft.peril,
                )
        gps_res, weather_res = await asyncio.gather(gps_task, weather_task)
    else:
        gps_res = {
            "photo_lat": photo_lat,
            "photo_lon": photo_lon,
            "gps_distance_km": None,
        }
        weather_res = {
            "weather_api_confirmed": bool(weather_confirmed_override) if weather_confirmed_override is not None else False,
            "weather_summary": "Plot coordinates unavailable for meteorological verification.",
        }

    # Query Taluka Memory Bank for regional peril cluster boost
    cluster_count = 0
    cluster_boost = False
    if policy_result.policy_found:
        cluster_info = MemoryBank().query_cluster(
            peril=resolved_draft.peril,
            lat=policy_result.plot_lat,
            lon=policy_result.plot_lon,
            taluka=policy_result.taluka,
        )
        cluster_count = int(cluster_info.get("count", 0))
        cluster_boost = bool(cluster_info.get("cluster_boost_applied", False))

    evidence_result = EvidenceResult(
        vision_damage_detected=bool(vision_res.get("vision_damage_detected", False)),
        vision_peril_match=bool(vision_res.get("vision_peril_match", False)),
        vision_summary=str(vision_res.get("vision_summary", "")),
        photo_lat=gps_res.get("photo_lat"),
        photo_lon=gps_res.get("photo_lon"),
        gps_distance_km=gps_res.get("gps_distance_km"),
        weather_api_confirmed=bool(weather_res.get("weather_api_confirmed", False)),
        weather_summary=str(weather_res.get("weather_summary", "")),
        taluka_cluster_count=cluster_count,
        cluster_boost_applied=cluster_boost,
    )
    ev_duration_ms = (vision_elapsed + (time.perf_counter() - t_ev)) * 1000.0
    trace.add_recorded_span(
        "evidence_vision_weather",
        duration_ms=round(ev_duration_ms, 2),
        status="ok" if (evidence_result.weather_api_confirmed and evidence_result.vision_peril_match) else "flagged",
        attributes={"cluster_count": cluster_count},
    )

    # 5. Deterministic RiskGate evaluation
    with trace.span("risk_gate"):
        decision = RiskGate().evaluate(
            draft=resolved_draft,
            policy=policy_result,
            evidence=evidence_result,
            guardrail_result=guard,
        )

    # Ensure Clause 21.5 is explicitly cited alongside 17.2/18.1 on evidence or land mismatches,
    # and never cite 15.4 for non-area-yield perils.
    flag_codes = {f.get("code") for f in decision.flags}
    if flag_codes & {"gps_offset_exceeded", "weather_contradiction", "crop_or_plot_mismatch"}:
        if policy_result.claim_track == "post_harvest_72hr" and "18.1" not in policy_result.cited_clauses:
            policy_result.cited_clauses.insert(0, "18.1")
        elif policy_result.claim_track == "localised_72hr" and "17.2" not in policy_result.cited_clauses:
            policy_result.cited_clauses.insert(0, "17.2")
        if "21.5" not in policy_result.cited_clauses:
            policy_result.cited_clauses.append("21.5")

    if policy_result.claim_track != "area_yield_cce":
        policy_result.cited_clauses = [c for c in policy_result.cited_clauses if c != "15.4"]

    # 6. Gated ledger/HITL persistence & vernacular receipt
    with trace.span("filing", {"action": decision.action}):
        claim_payload = {
            "farmer_id": resolved_draft.farmer_id or "",
            "farmer_name": resolved_draft.farmer_name or policy_result.farmer_name or "",
            "language": resolved_draft.language,
            "plot_number": resolved_draft.plot_number,
            "crop": resolved_draft.crop,
            "enrolled_crop": policy_result.enrolled_crop,
            "peril": resolved_draft.peril,
            "loss_date": resolved_draft.loss_date,
            "hours_since_loss": resolved_draft.hours_since_loss,
            "estimated_damage_pct": resolved_draft.estimated_damage_pct,
            "taluka": policy_result.taluka,
            "district": policy_result.district,
            "policy_number": policy_result.policy_number,
            "sum_insured_inr": policy_result.sum_insured_inr,
            "plot_lat": policy_result.plot_lat,
            "plot_lon": policy_result.plot_lon,
            "photo_lat": evidence_result.photo_lat,
            "photo_lon": evidence_result.photo_lon,
            "gps_distance_km": evidence_result.gps_distance_km,
            "weather_api_confirmed": evidence_result.weather_api_confirmed,
            "weather_summary": evidence_result.weather_summary,
            "vision_summary": evidence_result.vision_summary,
            "taluka_cluster_count": evidence_result.taluka_cluster_count,
            "cited_clauses": policy_result.cited_clauses,
            "decision_action": decision.action,
            "confidence_score": decision.confidence_score,
            "trace_spans": trace.to_summary(),
        }

        if persist_to_ledger:
            if decision.action == "AUTO_FILE":
                filed = submit_ncip_claim(claim_payload)
                decision.claim_id = filed.get("claim_id")
                if policy_result.policy_found and decision.claim_id:
                    MemoryBank().record_verified_claim(
                        claim_id=decision.claim_id,
                        taluka=policy_result.taluka or "Unknown",
                        district=policy_result.district or "Unknown",
                        peril=resolved_draft.peril,
                        lat=policy_result.plot_lat,
                        lon=policy_result.plot_lon,
                    )
            elif decision.action == "HITL_REVIEW":
                queued = enqueue_hitl_review(
                    claim_data=claim_payload,
                    flags=decision.flags,
                    confidence_score=decision.confidence_score,
                )
                decision.claim_id = queued.get("claim_id")
            else:
                decision.claim_id = f"PMFBY-CCE-{uuid.uuid4().hex[:4].upper()}"
        else:
            decision.claim_id = f"PMFBY-EVAL-{uuid.uuid4().hex[:4].upper()}"

        receipt = generate_vernacular_receipt(
            claim_id=decision.claim_id or "PMFBY-PENDING",
            farmer_name=resolved_draft.farmer_name or policy_result.farmer_name or "Farmer",
            crop=resolved_draft.crop or policy_result.enrolled_crop or "Crop",
            peril=resolved_draft.peril,
            action=decision.action,
            language=resolved_draft.language,
            plot_number=resolved_draft.plot_number,
            confidence_score=decision.confidence_score,
            cited_clauses=policy_result.cited_clauses,
            flags=decision.flags,
        )
        decision.vernacular_summary = receipt.get("vernacular_summary", decision.vernacular_summary)
        decision.audio_base64 = receipt.get("audio_base64")

    decision.trace_spans = trace.to_summary()
    return {
        "draft": resolved_draft,
        "policy": policy_result,
        "evidence": evidence_result,
        "decision": decision,
    }


async def process_claim_pipeline(
    draft: Optional[ClaimDraft] = None,
    transcript: Optional[str] = None,
    language_hint: Optional[str] = None,
    image_path: str = "",
    image_base64: str = "",
    photo_lat: Optional[float] = None,
    photo_lon: Optional[float] = None,
    weather_confirmed_override: Optional[bool] = None,
    vision_match_override: Optional[bool] = None,
    draft_overrides: Optional[dict[str, Any]] = None,
    persist_to_ledger: bool = True,
    use_adk_runner: Optional[bool] = None,
) -> GateDecision:
    """Async entrypoint returning GateDecision with populated OpenTelemetry trace_spans."""
    result = await run_claim_pipeline(
        draft=draft,
        transcript=transcript,
        language_hint=language_hint,
        image_path=image_path,
        image_base64=image_base64,
        photo_lat=photo_lat,
        photo_lon=photo_lon,
        weather_confirmed_override=weather_confirmed_override,
        vision_match_override=vision_match_override,
        draft_overrides=draft_overrides,
        persist_to_ledger=persist_to_ledger,
        use_adk_runner=use_adk_runner,
    )
    return result["decision"]
