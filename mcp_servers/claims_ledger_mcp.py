"""MCP Server 3: NCIP Claims Ledger, HITL Queue & Vernacular Receipt (`claims_ledger_mcp.py`)."""

from __future__ import annotations

import base64
import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from mcp.server.fastmcp import FastMCP

from backend.config import get_settings

logger = logging.getLogger(__name__)

mcp = FastMCP("fasalsetu-claims-ledger")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _generate_claim_id(prefix: str = "PMFBY") -> str:
    suffix = uuid.uuid4().hex[:4].upper()
    return f"{prefix}-2026-{suffix}"


def _read_json_list(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception as exc:
        logger.warning("Failed to read %s: %s", path, exc)
        return []


def _upsert_json_record(path: Path, record: dict[str, Any], key: str = "claim_id") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    records = _read_json_list(path)
    records = [r for r in records if r.get(key) != record.get(key)]
    records.append(record)
    with path.open("w", encoding="utf-8") as f:
        json.dump(records, f, indent=2, ensure_ascii=False)


def _write_firestore(collection_name: str, doc_id: str, data: dict[str, Any]) -> bool:
    settings = get_settings()
    if settings.USE_LOCAL_EMULATOR:
        return False
    try:
        from google.cloud import firestore

        client = firestore.Client(
            project=settings.GOOGLE_CLOUD_PROJECT,
            database=settings.FIRESTORE_DATABASE,
        )
        client.collection(collection_name).document(doc_id).set(data, timeout=5.0)
        return True
    except Exception as exc:
        logger.warning("Firestore write to %s failed, using local JSON fallback: %s", collection_name, exc)
        return False


def _synthesize_cloud_tts(text: str, language: str) -> Optional[str]:
    settings = get_settings()
    if settings.USE_LOCAL_EMULATOR:
        return None
    try:
        from google.cloud import texttospeech

        lang_map = {
            "mr": ("mr-IN", "mr-IN-Standard-A"),
            "hi": ("hi-IN", "hi-IN-Standard-A"),
            "hinglish": ("hi-IN", "hi-IN-Standard-A"),
            "en": ("en-IN", "en-IN-Standard-A"),
        }
        lang_code, voice_name = lang_map.get(language, ("mr-IN", "mr-IN-Standard-A"))
        client = texttospeech.TextToSpeechClient()
        synthesis_input = texttospeech.SynthesisInput(text=text)
        voice = texttospeech.VoiceSelectionParams(language_code=lang_code, name=voice_name)
        audio_config = texttospeech.AudioConfig(audio_encoding=texttospeech.AudioEncoding.MP3)
        response = client.synthesize_speech(
            input=synthesis_input,
            voice=voice,
            audio_config=audio_config,
            timeout=5.0,
        )
        return base64.b64encode(response.audio_content).decode("ascii")
    except Exception as exc:
        logger.warning("Cloud TTS unavailable, returning text-only receipt: %s", exc)
        return None


@mcp.tool()
def submit_ncip_claim(claim_data: dict[str, Any]) -> dict[str, Any]:
    """Submit a RiskGate-approved claim to the mock NCIP ledger (Firestore or local JSON)."""
    action = str(claim_data.get("decision_action") or claim_data.get("action") or "AUTO_FILE")
    if action not in {"AUTO_FILE", "APPROVED"}:
        return {
            "success": False,
            "error": f"Governance violation: cannot file claim with action '{action}' directly to NCIP ledger.",
        }

    settings = get_settings()
    claim_id = str(claim_data.get("claim_id") or "").strip() or _generate_claim_id("PMFBY")
    now = _now_iso()

    record = {
        **claim_data,
        "claim_id": claim_id,
        "status": "APPROVED" if action == "APPROVED" else "AUTO_FILED",
        "ncip_reference": f"NCIP-{claim_id}",
        "recorded_at": now,
    }

    wrote_firestore = _write_firestore("claims_ledger", claim_id, record)
    ledger_path = settings.local_data_dir / "claims_ledger.json"
    _upsert_json_record(ledger_path, record)

    return {
        "success": True,
        "claim_id": claim_id,
        "ncip_reference": record["ncip_reference"],
        "status": record["status"],
        "ledger_source": "firestore" if wrote_firestore else "local_json",
        "recorded_at": now,
        "record": record,
    }


@mcp.tool()
def enqueue_hitl_review(
    claim_data: dict[str, Any],
    flags: list[dict[str, Any]],
    confidence_score: float = 0.0,
    status: str = "HITL_PENDING",
) -> dict[str, Any]:
    """Hold an anomalous or flagged claim in the Human-in-the-Loop (HITL) adjuster queue."""
    settings = get_settings()
    claim_id = str(claim_data.get("claim_id") or "").strip() or _generate_claim_id("PMFBY-HITL")
    now = _now_iso()

    record = {
        **claim_data,
        "claim_id": claim_id,
        "status": status,
        "confidence_score": round(float(confidence_score), 4),
        "flags": list(flags or []),
        "recorded_at": now,
        "updated_at": now,
    }

    wrote_firestore = _write_firestore("hitl_queue", claim_id, record)
    queue_path = settings.local_data_dir / "hitl_queue.json"
    _upsert_json_record(queue_path, record)

    return {
        "success": True,
        "claim_id": claim_id,
        "status": status,
        "confidence_score": record["confidence_score"],
        "flags_count": len(record["flags"]),
        "queue_source": "firestore" if wrote_firestore else "local_json",
        "recorded_at": now,
    }


@mcp.tool()
def generate_vernacular_receipt(
    claim_id: str,
    farmer_name: str,
    crop: str,
    peril: str,
    action: str,
    language: str = "mr",
    plot_number: str = "",
    confidence_score: float = 0.0,
    cited_clauses: Optional[list[str]] = None,
    flags: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Generate a Marathi/Hindi/Hinglish/English claim receipt and optional Cloud TTS audio base64."""
    settings = get_settings()
    lang = (language or "mr").strip().lower()
    clauses_str = ", ".join(f"§{c.lstrip('§')}" for c in (cited_clauses or [])) or "§17.2"
    plot_label = plot_number or "N/A"
    farmer_label = farmer_name or "शेतकरी"
    flag_msgs = "; ".join(str(f.get("message", f.get("code", ""))) for f in (flags or []))

    if action == "AUTO_FILE":
        if lang == "mr":
            summary = (
                f"नमस्कार {farmer_label}, तुमचा {plot_label} मधील {crop} पिकाचा {peril} नुकसान दावा "
                f"(क्रमांक {claim_id}) PMFBY कलम {clauses_str} अंतर्गत यशस्वीरित्या NCIP वर नोंदवला गेला आहे. "
                f"विश्वासार्हता गुणांक {confidence_score:.0%} आहे."
            )
        elif lang in {"hi", "hinglish"}:
            summary = (
                f"Namaste {farmer_label}, aapka {plot_label} ({crop}) ka {peril} nuksan claim "
                f"ID {claim_id} PMFBY Clause {clauses_str} ke tahat NCIP par darj ho gaya hai. "
                f"Verification confidence {confidence_score:.0%} hai."
            )
        else:
            summary = (
                f"Claim {claim_id} for {farmer_label} ({plot_label}, {crop} - {peril}) has been "
                f"verified ({confidence_score:.0%} confidence) and filed to NCIP under PMFBY {clauses_str}."
            )
    elif action == "AREA_YIELD_GUIDANCE":
        if lang == "mr":
            summary = (
                f"नमस्कार {farmer_label}, {peril} सारख्या व्यापक नुकसानीसाठी वैयक्तिक ७२ तासांची तक्रार आवश्यक नाही. "
                f"PMFBY कलम §15.4 नुसार क्षेत्रीय पीक कापणी प्रयोगाद्वारे (CCE) भरपाई दिली जाईल (संदर्भ {claim_id})."
            )
        elif lang in {"hi", "hinglish"}:
            summary = (
                f"Namaste {farmer_label}, {peril} jaise vyapak nuksan ke liye 72-ghante ki individual filing zaroori nahi hai. "
                f"PMFBY Clause §15.4 (Area Approach CCE) ke tahat settlement hoga (Ref {claim_id})."
            )
        else:
            summary = (
                f"Guidance {claim_id}: Widespread {peril} losses are assessed via Area Approach CCE under "
                "PMFBY Clause §15.4; no individual 72-hour intimation is required."
            )
    elif action == "BLOCKED_GUARDRAIL":
        if lang == "mr":
            summary = (
                f"सुरक्षा सूचना ({claim_id}): दाव्याच्या तारखेत बदल किंवा नियम डावलण्याची विनंती नाकारण्यात आली आहे. "
                "कृपया मूळ व अचूक माहितीसह पुन्हा प्रयत्न करा."
            )
        elif lang in {"hi", "hinglish"}:
            summary = (
                f"Security Notice ({claim_id}): Date badalne ya policy check bypass karne ki request block kar di gayi hai. "
                "Kripya sahi aur mool jankari dein."
            )
        else:
            summary = (
                f"Security Block ({claim_id}): Request blocked due to prohibited date tampering or instruction override."
            )
    else:  # HITL_REVIEW
        if lang == "mr":
            summary = (
                f"नमस्कार {farmer_label}, {plot_label} ({crop}) साठी तुमचा दावा {claim_id} तपासणीसाठी "
                f"वरिष्ठ अधिकाऱ्यांकडे (HITL) पाठवला आहे. कारण: {flag_msgs or 'अतिरिक्त पडताळणी आवश्यक'}."
            )
        elif lang in {"hi", "hinglish"}:
            summary = (
                f"Namaste {farmer_label}, {plot_label} ({crop}) ke liye aapka claim {claim_id} "
                f"Human Adjuster (HITL) review ke liye bheja gaya hai. Reason: {flag_msgs or 'Evidence verification needed'}."
            )
        else:
            summary = (
                f"Claim {claim_id} for {farmer_label} ({plot_label}, {crop}) is held for Human Adjuster (HITL) "
                f"review prior to NCIP filing. Flags: {flag_msgs or 'Verification mismatch'}."
            )

    audio_b64 = _synthesize_cloud_tts(summary, lang)
    receipt = {
        "claim_id": claim_id,
        "language": lang,
        "action": action,
        "vernacular_summary": summary,
        "audio_base64": audio_b64,
        "tts_source": "google_cloud_tts" if audio_b64 else "local_text_only",
        "generated_at": _now_iso(),
    }

    receipts_path = settings.local_data_dir / "receipts.json"
    _upsert_json_record(receipts_path, receipt)

    return receipt


if __name__ == "__main__":
    mcp.run(transport="stdio")
