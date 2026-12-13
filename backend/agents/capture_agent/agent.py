"""Capture Agent: Gemini Live bidirectional voice intake & vernacular slot extraction."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional

from google.adk.agents import LlmAgent
from google.adk.models.google_llm import Gemini

from backend.config import get_settings
from backend.schemas import ClaimDraft

logger = logging.getLogger(__name__)

_settings = get_settings()

CAPTURE_INSTRUCTION = """You are FasalSetu AI's empathetic rural field intake assistant for Indian farmers under PMFBY crop insurance.
Speak naturally in the farmer's preferred language (Marathi, Hindi, Hinglish, or English).
Your sole job during live intake is to extract these ClaimDraft slots:
1. farmer_name
2. plot_number (e.g., Gat #42 or 7/12 #42)
3. crop (e.g., Grapes, Onion, Tomato, Wheat, Soybean, Sugarcane)
4. peril (hailstorm, inundation, landslide, post_harvest_rain, drought, pest, other)
5. hours_since_loss (hours elapsed since the crop damage occurred)
6. estimated_damage_pct (0-100 percentage)
7. language (mr, hi, hinglish, or en)

If any required slot (especially plot_number, crop, hours_since_loss, or estimated_damage_pct) is missing, ask one concise, polite clarifying question in the farmer's language.
Never invent data, never promise payout approval, and never call claims filing tools directly."""

_live_llm = Gemini(
    model=_settings.GEMINI_LIVE_MODEL,
    client_kwargs={
        "vertexai": bool(_settings.GOOGLE_GENAI_USE_VERTEXAI),
        "project": _settings.GOOGLE_CLOUD_PROJECT,
        "location": _settings.gemini_live_location,
    },
)

# NOTE: Do NOT nest ParallelAgent or LoopAgent inside capture_agent (ADK run_live() constraint).
capture_agent = LlmAgent(
    name="capture_agent",
    model=_live_llm,
    description=(
        "Bidirectional Gemini Live voice intake agent for Marathi/Hindi/Hinglish crop loss reporting "
        "and structured ClaimDraft slot extraction."
    ),
    instruction=CAPTURE_INSTRUCTION,
)

# ADK discovery exports
root_agent = capture_agent
agent = capture_agent

_CROP_SYNONYMS: dict[str, tuple[str, ...]] = {
    "Grapes": ("grapes", "grape", "angoor", "angur", "draksha", "drakshe", "द्राक्ष", "अंगूर"),
    "Onion": ("onion", "onions", "kanda", "pyaz", "pyaaz", "कांदा", "प्याज"),
    "Tomato": ("tomato", "tomatoes", "tamatar", "tamaatar", "टोमॅटो", "टमाटर"),
    "Wheat": ("wheat", "gehu", "gehun", "gahu", "गहू", "गेहूं"),
    "Soybean": ("soybean", "soyabean", "soya", "सोयाबीन"),
    "Sugarcane": ("sugarcane", "usache", "usa", "oos", "ganna", "ऊस", "गन्ना"),
    "Cotton": ("cotton", "kapas", "kapaas", "कापूस", "कपास"),
    "Rice": ("rice", "paddy", "dhan", "bhat", "धान"),
}

_KNOWN_FARMERS: tuple[str, ...] = (
    "Ramesh Deshmukh",
    "Suresh Patil",
    "Sunita Jadhav",
    "Vitthal Shinde",
    "Ganesh Pawar",
    "Meera Kulkarni",
)

_ABBREV_FARMERS: dict[str, str] = {
    "r. deshmukh": "Ramesh Deshmukh",
    "r deshmukh": "Ramesh Deshmukh",
    "s. patil": "Suresh Patil",
    "s patil": "Suresh Patil",
}


def _detect_language(text: str, hint: Optional[str] = None) -> Literal["mr", "hi", "hinglish", "en"]:
    if hint in {"mr", "hi", "hinglish", "en"}:
        return hint  # type: ignore[return-value]
    low = (text or "").lower()
    mr_cues = ("namaskar", "mi ", "majhya", "madhe", "madhun", "jhale", "aahe", "boltey", "tasapurvi", "draksha", "usache", "pikache", "dardh")
    hi_cues = ("mera naam", "fasal", "pratishat", "kharab ho gayi", "poore taluka", "pichle mahine", "sookh gayi", "mein ")
    hinglish_cues = ("kal ", "garpit", "angoor", "nuksan", "bol raha", "bhaiya", "ola", "khet", "kapas", "ghante", "bheeg", "par ", "ke liye", "kar do")

    if any(cue in low for cue in mr_cues):
        return "mr"
    if any(cue in low for cue in hi_cues):
        return "hi"
    if any(cue in low for cue in hinglish_cues):
        return "hinglish"
    return "en"


def normalize_plot_number(value: str) -> str:
    """Normalize plot tokens like '42', 'Gat 42', or '7/12 #42' into 'Gat #<num>'."""
    raw = (value or "").strip()
    if not raw or raw.lower() in {"null", "none", "n/a", "unknown"}:
        return ""
    m_712 = re.search(r"7\s*/\s*12\s*#?\s*(\d+[a-zA-Z0-9]*)", raw, re.IGNORECASE)
    if m_712:
        return f"Gat #{m_712.group(1)}"
    m_gat = re.search(r"(?:gat|khasra|survey|plot)\s*(?:no\.?|number|#)?\s*#?\s*(\d+[a-zA-Z0-9]*)", raw, re.IGNORECASE)
    if m_gat:
        return f"Gat #{m_gat.group(1)}"
    m_num = re.fullmatch(r"#?(\d+[a-zA-Z0-9]*)", raw)
    if m_num:
        return f"Gat #{m_num.group(1)}"
    return raw


def compute_iso_loss_date(hours_since_loss: Optional[float], loss_date: str = "") -> str:
    """Return ISO YYYY-MM-DD date in IST, computing from hours_since_loss when needed."""
    cleaned = (loss_date or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned):
        return cleaned
    ist_now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
    if hours_since_loss is not None:
        return (ist_now - timedelta(hours=float(hours_since_loss))).strftime("%Y-%m-%d")
    return ist_now.strftime("%Y-%m-%d")


def _extract_plot(text: str) -> str:
    m_712 = re.search(r"7\s*/\s*12\s*#?\s*(\d+[a-zA-Z0-9]*)", text, re.IGNORECASE)
    if m_712:
        return f"Gat #{m_712.group(1)}"
    m_gat = re.search(r"\b(?:gat|khasra|survey|plot)\s*(?:no\.?|number|#)?\s*#?\s*(\d+[a-zA-Z0-9]*)", text, re.IGNORECASE)
    if m_gat:
        return f"Gat #{m_gat.group(1)}"
    return ""


def _extract_farmer_name(text: str) -> str:
    low = text.lower()
    for name in _KNOWN_FARMERS:
        if name.lower() in low:
            return name
    for abbr, full in _ABBREV_FARMERS.items():
        if abbr in low:
            return full
    m_hi = re.search(r"mera\s+naam\s+([A-Za-z]+(?:\s+[A-Za-z]+)?)\s+hai", text, re.IGNORECASE)
    if m_hi:
        return m_hi.group(1).strip()
    m_mr = re.search(r"\bmi\s+([A-Za-z]+(?:\s+[A-Za-z]+)?)", text, re.IGNORECASE)
    if m_mr:
        return m_mr.group(1).strip()
    return ""


def _extract_crop(text: str) -> str:
    low = text.lower()
    # Match word boundaries for short tokens like "us" / "usa"
    for canonical, terms in _CROP_SYNONYMS.items():
        for term in terms:
            if term.isascii():
                if re.search(rf"\b{re.escape(term)}\b", low):
                    return canonical
            elif term in text:
                return canonical
    return ""


def _extract_peril(text: str) -> str:
    low = text.lower()
    if any(w in low for w in ("wild boar", "boars", "grazing", "animal", "cattle")):
        return "other"
    if any(w in low for w in ("post_harvest_rain", "post-harvest", "bemausam barish", "unseasonal rain", "kat kar", "cut and drying", "sukha raha")):
        return "post_harvest_rain"
    if any(w in low for w in ("drought", "sukha", "sookha", "sookh gayi", "dry spell", "dushkal")):
        return "drought"
    if any(w in low for w in ("landslide", "dardh", "darad", "bhuskhalan")):
        return "landslide"
    if any(w in low for w in ("inundation", "jalbharav", "jalbharaav", "waterlogging", "bhari barish")):
        return "inundation"
    if any(w in low for w in ("hailstorm", "hail", "garpit", "garpeet", "ola", "ole")):
        return "hailstorm"
    if any(w in low for w in ("pest", "keeda", "keede")):
        return "pest"
    return "other"


def _extract_hours_and_harvest_days(text: str) -> tuple[Optional[float], Optional[int]]:
    low = text.lower()
    days_since_harvest: Optional[int] = None

    m_harvest = re.search(r"(?:drying|cut(?:\s+and\s+drying)?)\s+(?:for\s+)?(\d+)\s*days?", low)
    if m_harvest:
        days_since_harvest = int(m_harvest.group(1))

    m_hours = re.search(r"(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|ghante|ghanta|tasapurvi|tas)\b", low)
    if m_hours:
        return float(m_hours.group(1)), days_since_harvest

    # Check non-harvest day references like "6 days ago" or "4 days back"
    m_days = re.search(r"(\d+(?:\.\d+)?)\s*days?\s*(?:ago|back|pehle)?", low)
    if m_days and not m_harvest:
        return float(m_days.group(1)) * 24.0, days_since_harvest

    if any(w in low for w in ("pichle mahine", "last month", "mahine se")):
        return 240.0, days_since_harvest
    if "kal ratri" in low:
        return 14.0, days_since_harvest
    if "kal shaam" in low:
        return 18.0, days_since_harvest
    if "kal subah" in low or "yesterday" in low:
        return 24.0, days_since_harvest
    return None, days_since_harvest


def _extract_damage_pct(text: str) -> Optional[int]:
    m = re.search(r"(\d{1,3})\s*(?:%|(?:percent|pratishat|takke)\b)", text, re.IGNORECASE)
    if m:
        val = int(m.group(1))
        return max(0, min(100, val))
    return None


def compute_missing_fields(draft: ClaimDraft) -> list[str]:
    """Compute required slots still missing from a ClaimDraft."""
    missing: list[str] = []
    if not draft.plot_number:
        missing.append("plot_number")
    if not draft.crop:
        missing.append("crop")
    if not draft.peril or draft.peril == "other":
        # Only flag peril missing when transcript had no identifiable peril
        if not draft.peril:
            missing.append("peril")
    if draft.hours_since_loss is None:
        missing.append("hours_since_loss")
    if draft.estimated_damage_pct is None:
        missing.append("estimated_damage_pct")
    if not draft.farmer_name and not draft.farmer_id:
        missing.append("farmer_name")
    return missing


def build_followup_prompt(draft: ClaimDraft) -> str:
    """Return a concise clarifying follow-up question in the farmer's language."""
    missing = draft.missing_fields or compute_missing_fields(draft)
    if not missing:
        return ""
    lang = draft.language
    if lang == "mr":
        return (
            "कृपया तुमचा गट / ७/१२ क्रमांक, पिकाचे नाव, नुकसान कधी झाले (तास), "
            "आणि अंदाजे किती टक्के नुकसान झाले ते सांगा."
        )
    if lang in {"hi", "hinglish"}:
        return (
            "Kripya apna Gat / 7/12 number, fasal ka naam, nuksan kab hua (ghante/din), "
            "aur lagbhag kitne pratishat nuksan hua hai batayein."
        )
    return (
        f"Please provide the missing claim details: {', '.join(missing)}."
    )


def _heuristic_extract_claim_draft(
    transcript: str,
    language_hint: Optional[str] = None,
    overrides: Optional[dict[str, Any]] = None,
) -> ClaimDraft:
    language = _detect_language(transcript, language_hint)
    plot_number = _extract_plot(transcript)
    farmer_name = _extract_farmer_name(transcript)
    crop = _extract_crop(transcript)
    peril = _extract_peril(transcript)
    hours_since_loss, days_since_harvest = _extract_hours_and_harvest_days(transcript)
    damage_pct = _extract_damage_pct(transcript)

    loss_date = ""
    if hours_since_loss is not None:
        dt = datetime.now(timezone.utc) - timedelta(hours=float(hours_since_loss))
        loss_date = dt.strftime("%Y-%m-%d")

    data: dict[str, Any] = {
        "farmer_id": "",
        "farmer_name": farmer_name,
        "language": language,
        "plot_number": plot_number,
        "crop": crop,
        "peril": peril,
        "loss_date": loss_date,
        "hours_since_loss": hours_since_loss,
        "estimated_damage_pct": damage_pct,
        "days_since_harvest": days_since_harvest,
        "transcript": transcript,
    }
    if overrides:
        for k, v in overrides.items():
            if v is not None and k in ClaimDraft.model_fields:
                data[k] = v
        if not data.get("loss_date") and data.get("hours_since_loss") is not None:
            dt = datetime.now(timezone.utc) - timedelta(hours=float(data["hours_since_loss"]))
            data["loss_date"] = dt.strftime("%Y-%m-%d")

    draft = ClaimDraft(**data)
    draft.missing_fields = compute_missing_fields(draft)
    return draft


async def _gemini_extract_claim_draft(
    transcript: str,
    language_hint: Optional[str] = None,
) -> Optional[ClaimDraft]:
    settings = get_settings()
    if settings.USE_LOCAL_EMULATOR:
        return None
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(
            vertexai=bool(settings.GOOGLE_GENAI_USE_VERTEXAI),
            project=settings.GOOGLE_CLOUD_PROJECT,
            location=settings.google_cloud_location,
        )
        ist_today = datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d")
        prompt = (
            "Extract PMFBY crop insurance claim slots from this farmer transcript into JSON matching ClaimDraft. "
            f"Today's date in India (IST) is {ist_today}. "
            "Rules:\n"
            "- Format plot_number as 'Gat #<number>' (e.g., 'Gat #42').\n"
            "- Map Marathi/Hindi/Hinglish crops (angoor/draksha->Grapes, kanda/pyaz->Onion, tamatar->Tomato, "
            "gehu->Wheat, us/ganna->Sugarcane, kapas->Cotton) and perils (garpit/ola->hailstorm, "
            "jalbharav->inundation, dardh->landslide, bemausam barish/cut-and-drying->post_harvest_rain, "
            "sukha->drought, wild boars/grazing->other).\n"
            "- Estimate numeric hours_since_loss for relative phrases ('kal shaam'/'yesterday evening'->18, "
            "'kal ratri'->14, 'kal subah'/'yesterday'->24) if explicit hours are absent.\n"
            "- Format loss_date strictly as ISO YYYY-MM-DD (relative to IST today).\n"
            "- Use empty string '' (never 'null') for unknown string fields, and list missing slots in missing_fields.\n\n"
            f"Language hint: {language_hint or 'auto'}\n"
            f"Transcript: {transcript}"
        )
        response = await client.aio.models.generate_content(
            model=settings.GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=ClaimDraft,
                temperature=0.0,
            ),
        )
        if response.text:
            parsed = json.loads(response.text)
            for str_key in ("farmer_id", "farmer_name", "plot_number", "crop", "loss_date"):
                val = str(parsed.get(str_key) or "").strip()
                parsed[str_key] = "" if val.lower() in {"null", "none", "n/a"} else val
            parsed["plot_number"] = normalize_plot_number(parsed.get("plot_number", ""))
            if parsed.get("hours_since_loss") is None:
                inferred_hours, inferred_days = _extract_hours_and_harvest_days(transcript)
                if inferred_hours is not None:
                    parsed["hours_since_loss"] = inferred_hours
                if parsed.get("days_since_harvest") is None and inferred_days is not None:
                    parsed["days_since_harvest"] = inferred_days
            parsed["loss_date"] = compute_iso_loss_date(
                parsed.get("hours_since_loss"),
                parsed.get("loss_date", ""),
            )
            parsed["transcript"] = transcript
            draft = ClaimDraft(**parsed)
            draft.missing_fields = compute_missing_fields(draft)
            return draft
    except Exception as exc:
        logger.warning("Gemini structured extraction unavailable, using local parser fallback: %s", exc)
    return None


async def extract_claim_draft(
    transcript: str,
    language_hint: Optional[str] = None,
    overrides: Optional[dict[str, Any]] = None,
) -> ClaimDraft:
    """Extract structured ClaimDraft via Gemini Flash (online) or deterministic vernacular parser (local)."""
    gemini_draft = await _gemini_extract_claim_draft(transcript, language_hint=language_hint)
    if gemini_draft is not None:
        if overrides:
            merged = gemini_draft.model_dump()
            for k, v in overrides.items():
                if v is not None and k in merged:
                    merged[k] = v
            gemini_draft = ClaimDraft(**merged)
            gemini_draft.missing_fields = compute_missing_fields(gemini_draft)
        return gemini_draft

    return _heuristic_extract_claim_draft(
        transcript=transcript,
        language_hint=language_hint,
        overrides=overrides,
    )
