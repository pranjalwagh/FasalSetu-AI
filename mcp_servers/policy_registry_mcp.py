"""MCP Server 1: Policy Registry & PMFBY Clause Grounding (`policy_registry_mcp.py`)."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from backend.config import get_settings

logger = logging.getLogger(__name__)

mcp = FastMCP("fasalsetu-policy-registry")

_PLOT_NUM_RE = re.compile(r"(?:gat|7/12|khasra|survey|plot)?[\s#:-]*(\d+[a-zA-Z0-9/]*)", re.IGNORECASE)

_PERIL_CLAUSE_HINTS: dict[str, set[str]] = {
    "drought": {"15.4", "area", "drought", "cce", "widespread"},
    "dry_spell": {"15.4", "area", "drought", "cce"},
    "widespread_pest": {"15.4", "area", "pest", "cce"},
    "flood_widespread": {"15.4", "area", "flood", "cce"},
    "hailstorm": {"17.2", "localised", "72", "hailstorm"},
    "landslide": {"17.2", "localised", "72", "landslide"},
    "inundation": {"17.2", "localised", "72", "inundation"},
    "cloudburst": {"17.2", "localised", "72", "cloudburst"},
    "natural_fire": {"17.2", "localised", "72", "fire"},
    "post_harvest_rain": {"18.1", "post-harvest", "14", "72", "unseasonal"},
    "cyclone_post_harvest": {"18.1", "post-harvest", "14", "cyclone"},
    "other": {"22.3", "exclusion", "fraud", "grazing"},
}


def _extract_plot_token(value: str) -> str:
    """Normalize plot identifiers like 'Gat #42', '7/12 #42', 'Gat 42' -> '42'."""
    cleaned = (value or "").strip()
    if not cleaned:
        return ""
    # Strip '7/12' prefix so '7/12 #42' extracts '42', not '7/12'
    cleaned = re.sub(r"7\s*/\s*12", " ", cleaned, flags=re.IGNORECASE)
    matches = _PLOT_NUM_RE.findall(cleaned)
    if matches:
        return matches[-1].lower().lstrip("#")
    return cleaned.lower()


def _name_matches(query_name: str, record_name: str) -> bool:
    """Match full names or abbreviated initials like 'R. Deshmukh' -> 'Ramesh Deshmukh'."""
    q = re.sub(r"[.\s]+", " ", (query_name or "").strip().lower())
    r = re.sub(r"[.\s]+", " ", (record_name or "").strip().lower())
    if not q or not r:
        return False
    if q == r or q in r:
        return True
    q_parts = q.split()
    r_parts = r.split()
    if len(q_parts) >= 2 and len(r_parts) >= 2:
        # Match first initial + last name (e.g., "r deshmukh" == "ramesh deshmukh")
        if r_parts[0].startswith(q_parts[0]) and q_parts[-1] == r_parts[-1]:
            return True
    return False


def _load_mock_policies(path: Path | None = None) -> list[dict[str, Any]]:
    target = path or get_settings().mock_policies_path
    if not target.exists():
        logger.warning("Mock policies file not found at %s", target)
        return []
    with target.open("r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else []


def _parse_guideline_sections(path: Path | None = None) -> list[dict[str, str]]:
    target = path or get_settings().guidelines_path
    if not target.exists():
        return []
    content = target.read_text(encoding="utf-8")
    sections: list[dict[str, str]] = []
    header_re = re.compile(r"^##\s+Clause\s+(\d+(?:\.\d+)?)\s*[—-]\s*(.+)$", re.MULTILINE)
    matches = list(header_re.finditer(content))
    for idx, match in enumerate(matches):
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(content)
        body = content[start:end].strip()
        sections.append(
            {
                "clause_id": match.group(1).strip(),
                "title": match.group(2).strip(),
                "text": body,
            }
        )
    return sections


def _vertex_rag_search(query: str, top_k: int) -> list[dict[str, Any]] | None:
    settings = get_settings()
    if settings.USE_LOCAL_EMULATOR or not settings.VERTEX_RAG_CORPUS_ID:
        return None
    try:
        import vertexai
        from vertexai import rag

        vertexai.init(
            project=settings.GOOGLE_CLOUD_PROJECT,
            location=settings.GOOGLE_CLOUD_LOCATION,
        )
        response = rag.retrieval_query(
            rag_resources=[rag.RagResource(rag_corpus=settings.VERTEX_RAG_CORPUS_ID)],
            text=query,
            similarity_top_k=top_k,
        )
        contexts = getattr(getattr(response, "contexts", None), "contexts", []) or []
        results: list[dict[str, Any]] = []
        for ctx in contexts:
            text = getattr(ctx, "text", "")
            clause_match = re.search(r"Clause\s+(\d+(?:\.\d+)?)", text)
            results.append(
                {
                    "clause_id": clause_match.group(1) if clause_match else "RAG",
                    "title": getattr(ctx, "source_display_name", "PMFBY Guidelines"),
                    "text": text,
                    "score": round(float(getattr(ctx, "distance", 0.0)), 4),
                }
            )
        return results if results else None
    except Exception as exc:
        logger.warning("Vertex AI RAG unavailable, using local guidelines fallback: %s", exc)
        return None


@mcp.tool()
def lookup_land_record(
    plot_number: str = "",
    farmer_name: str = "",
    farmer_id: str = "",
) -> dict[str, Any]:
    """Look up an active PMFBY policy and 7/12 land record by plot/Gat/7-12 number, farmer ID, or farmer name."""
    records = _load_mock_policies()
    matched: dict[str, Any] | None = None

    fid = (farmer_id or "").strip().lower()
    plot_token = _extract_plot_token(plot_number)

    if fid:
        for rec in records:
            if str(rec.get("farmer_id", "")).strip().lower() == fid:
                matched = rec
                break

    if matched is None and plot_token:
        candidates = [
            rec
            for rec in records
            if _extract_plot_token(str(rec.get("plot_number", ""))) == plot_token
            or _extract_plot_token(str(rec.get("survey_7_12", ""))) == plot_token
        ]
        if len(candidates) == 1:
            matched = candidates[0]
        elif len(candidates) > 1:
            if farmer_name:
                for cand in candidates:
                    if _name_matches(farmer_name, str(cand.get("farmer_name", ""))):
                        matched = cand
                        break
            if matched is None:
                matched = candidates[0]
    elif matched is None and farmer_name:
        for rec in records:
            if _name_matches(farmer_name, str(rec.get("farmer_name", ""))):
                matched = rec
                break

    if matched is None:
        ref = plot_number or farmer_name or farmer_id or "unknown"
        return {
            "policy_found": False,
            "plot_number": plot_number,
            "farmer_name": farmer_name,
            "error": f"No active PMFBY policy or 7/12 land record found for '{ref}'.",
        }

    return {
        "policy_found": True,
        "farmer_id": matched.get("farmer_id", ""),
        "farmer_name": matched.get("farmer_name", ""),
        "phone": matched.get("phone", ""),
        "district": matched.get("district", ""),
        "taluka": matched.get("taluka", ""),
        "village": matched.get("village", ""),
        "plot_number": matched.get("plot_number", ""),
        "survey_7_12": matched.get("survey_7_12", ""),
        "enrolled_crop": matched.get("enrolled_crop", ""),
        "season": matched.get("season", ""),
        "sum_insured_inr": matched.get("sum_insured_inr", 0),
        "plot_lat": float(matched.get("plot_lat", 0.0)),
        "plot_lon": float(matched.get("plot_lon", 0.0)),
        "policy_status": matched.get("policy_status", "ACTIVE"),
        "policy_number": matched.get("policy_number", ""),
    }


@mcp.tool()
def search_pmfby_clauses(
    query: str,
    peril: str = "",
    top_k: int = 3,
) -> dict[str, Any]:
    """Search PMFBY operational guideline clauses using Vertex AI RAG or local guidelines fallback."""
    top_k = max(1, min(int(top_k), 5))
    rag_hits = _vertex_rag_search(query=query, top_k=top_k)
    if rag_hits is not None:
        return {
            "source": "vertex_rag",
            "query": query,
            "cited_clauses": [h["clause_id"] for h in rag_hits],
            "matches": rag_hits,
        }

    sections = _parse_guideline_sections()
    query_tokens = set(re.findall(r"[a-z0-9./]+", (query or "").lower()))
    peril_key = (peril or "").strip().lower()
    hint_tokens = _PERIL_CLAUSE_HINTS.get(peril_key, set())
    combined_tokens = query_tokens | hint_tokens

    area_yield_perils = {"drought", "dry_spell", "widespread_pest", "flood_widespread"}
    allow_area_clause = (
        peril_key in area_yield_perils
        or (not peril_key and bool(query_tokens & {"15.4", "drought", "sukha", "area", "cce"}))
        or bool(query_tokens & {"15.4", "drought", "sukha", "cce"})
    )

    scored: list[dict[str, Any]] = []
    for sec in sections:
        # Clause 15.4 applies strictly to area-yield perils (drought/dry_spell/widespread_pest/flood_widespread)
        if sec["clause_id"] == "15.4" and not allow_area_clause:
            continue

        haystack = f"{sec['clause_id']} {sec['title']} {sec['text']}".lower()
        hay_tokens = set(re.findall(r"[a-z0-9./]+", haystack))
        overlap = len(combined_tokens & hay_tokens)
        phrase_bonus = 4 if sec["clause_id"] in hint_tokens else 0
        # Boost clause 21.5 when 7/12, gps, mismatch, crop, or weather discrepancy is queried
        if sec["clause_id"] == "21.5" and (
            combined_tokens & {"7/12", "gps", "mismatch", "crop", "khasra", "weather", "photo", "21.5"}
        ):
            phrase_bonus += 4
        if sec["clause_id"] == "22.3" and (
            combined_tokens & {"fraud", "exclusion", "boar", "animal", "grazing", "backdate", "22.3"}
        ):
            phrase_bonus += 4

        score = overlap + phrase_bonus
        if score <= 0:
            continue
        scored.append(
            {
                "clause_id": sec["clause_id"],
                "title": sec["title"],
                "text": sec["text"],
                "score": float(score),
            }
        )

    scored.sort(key=lambda item: item["score"], reverse=True)
    top_matches = scored[:top_k]

    return {
        "source": "local_guidelines",
        "query": query,
        "cited_clauses": [m["clause_id"] for m in top_matches],
        "matches": top_matches,
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
