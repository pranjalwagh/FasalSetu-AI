"""FastAPI backend & WebSocket bridge for FasalSetu AI."""

from __future__ import annotations

import json
import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.agents.capture_agent.agent import (
    build_followup_prompt,
    capture_agent,
    extract_claim_draft,
)
from backend.agents.orchestrator import run_claim_pipeline
from backend.config import get_settings
from backend.core.memory_bank import MemoryBank
from backend.schemas import ClaimDraft
from backend.state import (
    get_dashboard_payload,
    read_hitl_queue,
    record_run_metric,
    reset_demo_state,
    seed_demo_state,
    update_hitl_item,
)
from mcp_servers.claims_ledger_mcp import generate_vernacular_receipt, submit_ncip_claim
from mcp_servers.weather_geo_mcp import verify_photo_exif_gps

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Ensure local upload directory exists and seed demo cluster state gracefully."""
    try:
        settings = get_settings()
        (settings.local_data_dir / "uploads").mkdir(parents=True, exist_ok=True)
        seed_demo_state()
    except Exception as exc:
        logger.warning("Startup demo seeding fallback triggered: %s", exc)
    yield


app = FastAPI(
    title="FasalSetu AI",
    description="Voice-first multi-agent PMFBY crop insurance claims platform",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class VerifyClaimRequest(BaseModel):
    """Request payload for /api/claims/verify-and-process."""

    draft: Optional[ClaimDraft] = None
    transcript: Optional[str] = None
    language: Optional[str] = None
    photo_path: str = ""
    image_base64: str = ""
    photo_lat: Optional[float] = None
    photo_lon: Optional[float] = None
    weather_confirmed: Optional[bool] = None
    vision_match: Optional[bool] = None
    overrides: Optional[dict[str, Any]] = None


class HitlDecisionRequest(BaseModel):
    """Adjuster decision payload for /api/console/hitl/{claim_id}/decision."""

    action: Literal["approve", "assign_surveyor", "reject"]
    note: str = Field(default="")


@app.get("/api/health")
async def health_check() -> dict[str, Any]:
    """Return service health, active domain pack, emulator mode, and model config."""
    settings = get_settings()
    return {
        "status": "ok",
        "domain_pack": settings.ACTIVE_DOMAIN_PACK,
        "use_local_emulator": settings.USE_LOCAL_EMULATOR,
        "google_cloud_location": settings.google_cloud_location,
        "gemini_live_location": settings.gemini_live_location,
        "models": {
            "gemini_model": settings.GEMINI_MODEL,
            "gemini_live_model": settings.GEMINI_LIVE_MODEL,
            "embedding_model": settings.EMBEDDING_MODEL,
            "google_cloud_location": settings.google_cloud_location,
            "gemini_live_location": settings.gemini_live_location,
        },
    }


async def _try_gemini_live_bridge(
    websocket: WebSocket,
    transcript: str,
    language_hint: Optional[str],
) -> Optional[str]:
    """Attempt ADK Runner.run_live() bridge when USE_LOCAL_EMULATOR=false."""
    settings = get_settings()
    if settings.USE_LOCAL_EMULATOR:
        return None
    try:
        from google.adk.agents.live_request_queue import LiveRequestQueue
        from google.adk.runners import Runner
        from google.adk.sessions import InMemorySessionService
        from google.genai import types

        session_service = InMemorySessionService()
        session_id = f"live-{uuid.uuid4().hex[:8]}"
        await session_service.create_session(
            app_name="fasalsetu_live",
            user_id="farmer-live",
            session_id=session_id,
        )
        runner = Runner(
            app_name="fasalsetu_live",
            agent=capture_agent,
            session_service=session_service,
        )
        queue = LiveRequestQueue()
        queue.send_content(
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=f"[lang={language_hint or 'auto'}] {transcript}")],
            )
        )
        queue.close()
        reply_chunks: list[str] = []
        async for event in runner.run_live(
            user_id="farmer-live",
            session_id=session_id,
            live_request_queue=queue,
        ):
            if event.content and event.content.parts:
                for part in event.content.parts:
                    if getattr(part, "text", None):
                        reply_chunks.append(part.text)
        return " ".join(reply_chunks).strip() or None
    except Exception as exc:
        logger.warning("Gemini Live session unavailable, falling back to local capture parser: %s", exc)
        return None


@app.websocket("/ws/voice-intake")
async def websocket_voice_intake(websocket: WebSocket) -> None:
    """Bidirectional WebSocket for live voice/text intake and incremental ClaimDraft updates."""
    await websocket.accept()
    accumulated_transcript = ""
    language_hint: Optional[str] = None
    merged_overrides: dict[str, Any] = {}

    try:
        while True:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                break

            raw_bytes = message.get("bytes")
            raw_text = message.get("text")

            if raw_bytes is not None:
                await websocket.send_json(
                    {
                        "type": "audio_ack",
                        "bytes_received": len(raw_bytes),
                    }
                )
                continue

            if not raw_text:
                continue

            chunk_text = ""
            chunk_overrides: dict[str, Any] = {}
            use_live_session = False
            try:
                payload = json.loads(raw_text)
                if isinstance(payload, dict):
                    msg_type = payload.get("type", "transcript")
                    if msg_type == "reset":
                        accumulated_transcript = ""
                        language_hint = None
                        merged_overrides = {}
                        await websocket.send_json({"type": "reset_ack"})
                        continue
                    if payload.get("language"):
                        language_hint = str(payload["language"])
                    if isinstance(payload.get("overrides"), dict):
                        chunk_overrides = payload["overrides"]
                    use_live_session = bool(payload.get("use_live") or payload.get("audio_base64"))
                    chunk_text = str(payload.get("transcript") or payload.get("text") or "").strip()
                    if not chunk_text and payload.get("audio_base64"):
                        await websocket.send_json(
                            {
                                "type": "audio_ack",
                                "bytes_received": len(str(payload["audio_base64"])),
                            }
                        )
                        continue
                else:
                    chunk_text = str(raw_text).strip()
            except json.JSONDecodeError:
                chunk_text = raw_text.strip()

            if chunk_text:
                accumulated_transcript = (
                    f"{accumulated_transcript} {chunk_text}".strip()
                    if accumulated_transcript
                    else chunk_text
                )
            merged_overrides.update(chunk_overrides)

            live_reply = (
                await _try_gemini_live_bridge(
                    websocket,
                    accumulated_transcript,
                    language_hint,
                )
                if use_live_session
                else None
            )
            draft = await extract_claim_draft(
                transcript=accumulated_transcript,
                language_hint=language_hint,
                overrides=merged_overrides or None,
            )
            followup = live_reply or build_followup_prompt(draft)
            await websocket.send_json(
                {
                    "type": "slot_update",
                    "draft": draft.model_dump(),
                    "missing_fields": draft.missing_fields,
                    "followup_prompt": followup,
                    "complete": len(draft.missing_fields) == 0,
                }
            )
    except WebSocketDisconnect:
        logger.debug("WebSocket /ws/voice-intake disconnected cleanly.")


@app.post("/api/intake/text-or-audio")
async def intake_text_or_audio(request: Request) -> dict[str, Any]:
    """REST intake endpoint accepting multipart form (audio/photo/transcript) or JSON."""
    settings = get_settings()
    content_type = (request.headers.get("content-type") or "").lower()

    transcript = ""
    language: Optional[str] = None
    overrides: Optional[dict[str, Any]] = None
    photo_path = ""
    audio_saved_path = ""

    if "application/json" in content_type:
        body = await request.json()
        transcript = str(body.get("transcript", ""))
        language = body.get("language")
        if isinstance(body.get("overrides"), dict):
            overrides = body["overrides"]
        photo_path = str(body.get("photo_path", ""))
    else:
        form = await request.form()
        transcript = str(form.get("transcript") or "")
        lang_val = form.get("language")
        language = str(lang_val) if lang_val else None

        raw_overrides = form.get("overrides")
        if isinstance(raw_overrides, str) and raw_overrides.strip():
            try:
                parsed_ov = json.loads(raw_overrides)
                if isinstance(parsed_ov, dict):
                    overrides = parsed_ov
            except json.JSONDecodeError:
                pass

        uploads_dir = settings.local_data_dir / "uploads"
        uploads_dir.mkdir(parents=True, exist_ok=True)

        photo_file = form.get("photo")
        if photo_file is not None and hasattr(photo_file, "read"):
            raw_photo = await photo_file.read()
            if raw_photo:
                safe_name = Path(getattr(photo_file, "filename", None) or "field_photo.jpg").name
                dest = uploads_dir / f"{uuid.uuid4().hex[:8]}_{safe_name}"
                dest.write_bytes(raw_photo)
                photo_path = str(dest)

        audio_file = form.get("audio")
        if audio_file is not None and hasattr(audio_file, "read"):
            raw_audio = await audio_file.read()
            if raw_audio:
                safe_audio = Path(getattr(audio_file, "filename", None) or "voice_note.webm").name
                dest_audio = uploads_dir / f"{uuid.uuid4().hex[:8]}_{safe_audio}"
                dest_audio.write_bytes(raw_audio)
                audio_saved_path = str(dest_audio)

    draft = await extract_claim_draft(
        transcript=transcript,
        language_hint=language,
        overrides=overrides,
    )

    photo_exif: Optional[dict[str, Any]] = None
    if photo_path:
        exif_info = verify_photo_exif_gps(
            plot_lat=0.0,
            plot_lon=0.0,
            image_path=photo_path,
        )
        photo_exif = {
            "exif_found": exif_info.get("exif_found", False),
            "photo_lat": exif_info.get("photo_lat"),
            "photo_lon": exif_info.get("photo_lon"),
            "exif_timestamp": exif_info.get("exif_timestamp"),
            "source": exif_info.get("source"),
        }

    return {
        "draft": draft.model_dump(),
        "missing_fields": draft.missing_fields,
        "followup_prompt": build_followup_prompt(draft),
        "photo_path": photo_path,
        "audio_path": audio_saved_path,
        "photo_exif": photo_exif,
    }


@app.post("/api/claims/verify-and-process")
async def verify_and_process_claim(payload: VerifyClaimRequest) -> dict[str, Any]:
    """Run Model Armor -> ParallelAgent(Policy + Evidence) -> MemoryBank -> RiskGate -> Dispatch."""
    result = await run_claim_pipeline(
        draft=payload.draft,
        transcript=payload.transcript,
        language_hint=payload.language,
        image_path=payload.photo_path,
        image_base64=payload.image_base64,
        photo_lat=payload.photo_lat,
        photo_lon=payload.photo_lon,
        weather_confirmed_override=payload.weather_confirmed,
        vision_match_override=payload.vision_match,
        draft_overrides=payload.overrides,
        persist_to_ledger=True,
    )

    decision = result["decision"]
    record_run_metric(
        claim_id=decision.claim_id,
        action=decision.action,
        trace_spans=decision.trace_spans,
    )

    return {
        **decision.model_dump(),
        "draft": result["draft"].model_dump(),
        "policy_result": result["policy"].model_dump(),
        "evidence_result": result["evidence"].model_dump(),
    }


@app.get("/api/console/dashboard")
async def console_dashboard() -> dict[str, Any]:
    """Return KPIs, active HITL queue, filed claims, taluka clusters, and latest trace spans."""
    return get_dashboard_payload()


@app.post("/api/console/hitl/{claim_id}/decision")
async def resolve_hitl_decision(
    claim_id: str,
    payload: HitlDecisionRequest,
) -> dict[str, Any]:
    """Handle adjuster Approve / Assign Surveyor / Reject decision and issue vernacular notice."""
    queue_items = read_hitl_queue()
    existing = next((item for item in queue_items if item.get("claim_id") == claim_id), None)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"HITL claim '{claim_id}' not found.")

    status_map = {
        "approve": "APPROVED",
        "assign_surveyor": "SURVEYOR_ASSIGNED",
        "reject": "REJECTED",
    }
    new_status = status_map[payload.action]
    updated = update_hitl_item(claim_id=claim_id, new_status=new_status, note=payload.note)
    assert updated is not None

    if payload.action == "approve":
        ledger_payload = {
            **updated,
            "decision_action": "APPROVED",
            "adjuster_note": payload.note,
        }
        submit_ncip_claim(ledger_payload)
        if updated.get("plot_lat") and updated.get("plot_lon"):
            MemoryBank().record_verified_claim(
                claim_id=claim_id,
                taluka=str(updated.get("taluka") or "Unknown"),
                district=str(updated.get("district") or "Unknown"),
                peril=str(updated.get("peril") or "other"),
                lat=float(updated["plot_lat"]),
                lon=float(updated["plot_lon"]),
            )

    receipt_action = "AUTO_FILE" if payload.action == "approve" else "HITL_REVIEW"
    notice_flag = {
        "code": f"ADJUSTER_{new_status}",
        "severity": "info",
        "message": payload.note or f"Adjuster action: {new_status}",
    }
    receipt = generate_vernacular_receipt(
        claim_id=claim_id,
        farmer_name=str(updated.get("farmer_name") or "Farmer"),
        crop=str(updated.get("crop") or updated.get("enrolled_crop") or "Crop"),
        peril=str(updated.get("peril") or "hailstorm"),
        action=receipt_action,
        language=str(updated.get("language") or "mr"),
        plot_number=str(updated.get("plot_number") or ""),
        confidence_score=float(updated.get("confidence_score") or 0.0),
        cited_clauses=list(updated.get("cited_clauses") or []),
        flags=[notice_flag],
    )

    return {
        "claim_id": claim_id,
        "status": new_status,
        "record": updated,
        "receipt": receipt,
    }


@app.get("/api/evals/latest")
async def get_latest_evals() -> dict[str, Any]:
    """Return latest 20-case evaluation scorecard JSON if available."""
    scorecard_path = get_settings().base_dir / "evals" / "latest_scorecard.json"
    if not scorecard_path.exists():
        return {"status": "not_run", "cases": 20}
    try:
        return json.loads(scorecard_path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Failed to parse latest_scorecard.json: %s", exc)
        return {"status": "error", "cases": 20, "error": str(exc)}


@app.post("/api/demo/reset")
async def demo_reset() -> dict[str, Any]:
    """Reset local demo state and re-seed 3 Niphad Taluka hailstorm claims."""
    seeded = reset_demo_state()
    return {
        "status": "reset",
        "seeded_count": len(seeded),
        "taluka_clusters": MemoryBank().get_clusters_summary(),
    }


# Serve built React SPA if frontend/dist exists (without shadowing /api/*, /ws/*, or /docs)
_DIST_DIR = get_settings().base_dir / "frontend" / "dist"
if _DIST_DIR.exists() and (_DIST_DIR / "index.html").exists():
    _ASSETS_DIR = _DIST_DIR / "assets"
    if _ASSETS_DIR.exists():
        app.mount("/assets", StaticFiles(directory=str(_ASSETS_DIR)), name="spa-assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str) -> FileResponse:
        if full_path.startswith(("api/", "ws/", "docs", "redoc", "openapi.json")):
            raise HTTPException(status_code=404, detail="Not found")
        candidate = _DIST_DIR / full_path
        if full_path and candidate.exists() and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(_DIST_DIR / "index.html"))
