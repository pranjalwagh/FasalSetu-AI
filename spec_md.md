# FasalSetu AI — Technical Specification (`SPEC.md`)

## 1. Repository Structure
```text
fasalsetu-ai/
├── GEMINI.md                          # Antigravity workspace rules (auto-loaded)
├── SPEC.md                            # This technical specification
├── TASKS.md                           # Phased build checklist
├── .env                               # Created from ENV_SETUP.md
├── Dockerfile                         # Single-container Cloud Run build (FastAPI + static React)
├── domain_packs/
│   └── pmfby_agri/
│       ├── policy.yaml                # Created from POLICY_RULES.md
│       ├── mock_policies.json         # Created from MOCK_POLICIES.md
│       └── pmfby_guidelines.md        # Grounding clauses for RAG
├── mcp_servers/
│   ├── policy_registry_mcp.py         # MCP server: 7/12 lookup + PMFBY clause search
│   ├── weather_geo_mcp.py             # MCP server: EXIF GPS check + Open-Meteo weather API
│   └── claims_ledger_mcp.py           # MCP server: Mock NCIP filing + HITL queue + Audio receipt
├── backend/
│   ├── main.py                        # FastAPI server (REST + WebSocket voice + static UI)
│   ├── config.py                      # Settings loaded from .env
│   ├── schemas.py                     # Pydantic v2 models
│   ├── core/
│   │   ├── guardrails.py              # Model Armor wrapper + PII redaction + injection filter
│   │   ├── risk_gate.py               # Deterministic policy.yaml evaluator
│   │   ├── memory_bank.py             # Taluka storm cluster memory (Vertex Memory / Firestore)
│   │   └── telemetry.py               # OpenTelemetry tracer + UI trace summary builder
│   └── agents/
│       ├── __init__.py
│       ├── capture_agent/             # Gemini Live voice + slot extraction (Marathi/Hindi/Hinglish)
│       │   ├── __init__.py
│       │   └── agent.py
│       └── verification_pipeline/     # ADK ParallelAgent(Policy, Evidence) -> Gate -> Filing/FollowUp
│           ├── __init__.py
│           └── agent.py
├── frontend/                          # React + Vite + Tailwind CSS
│   ├── src/
│   │   ├── App.tsx                    # Tab/Split toggle: Field App + Adjuster Console
│   │   ├── components/
│   │   │   ├── FarmerFieldApp.tsx     # Voice mic, waveform, noise toggle, photo upload, slots, receipt
│   │   │   ├── AdjusterConsole.tsx    # KPIs, HITL queue, flags, Approve/Surveyor/Reject actions
│   │   │   ├── LiveTracePanel.tsx     # Dark-slate OpenTelemetry latency bar widget
│   │   │   └── ClusterMemoryCard.tsx  # Taluka Memory Bank cluster widget
└── evals/
    ├── eval_cases.json                # Created from EVAL_CASES.md (20 automated test cases)
    └── run_evals.py                   # CLI runner outputting pass-rate scorecard JSON & table
```

## 2. Core Pydantic v2 Schemas (`backend/schemas.py`)
- `ClaimDraft`:
  - `farmer_id: str`, `farmer_name: str`, `language: Literal["mr", "hi", "hinglish", "en"]`
  - `plot_number: str` (e.g., `"Gat #42"` / `"7/12 #42"`)
  - `crop: str`, `peril: Literal["hailstorm", "inundation", "landslide", "post_harvest_rain", "drought", "pest", "other"]`
  - `loss_date: str` (ISO `YYYY-MM-DD`), `hours_since_loss: float`, `estimated_damage_pct: int`
  - `transcript: str`, `missing_fields: list[str]`
- `PolicyResult`:
  - `policy_found: bool`, `enrolled_crop: Optional[str]`, `crop_matches: bool`, `plot_lat: float`, `plot_lon: float`
  - `claim_track: Literal["localised_72hr", "post_harvest_72hr", "area_yield_cce", "ineligible"]`
  - `within_window: bool`, `cited_clauses: list[str]`, `policy_notes: str`
- `EvidenceResult`:
  - `vision_damage_detected: bool`, `vision_peril_match: bool`, `vision_summary: str`
  - `photo_lat: Optional[float]`, `photo_lon: Optional[float]`, `gps_distance_km: Optional[float]`
  - `weather_api_confirmed: bool`, `weather_summary: str`
  - `taluka_cluster_count: int`, `cluster_boost_applied: bool`
- `GateDecision`:
  - `action: Literal["AUTO_FILE", "HITL_REVIEW", "BLOCKED_GUARDRAIL", "AREA_YIELD_GUIDANCE"]`
  - `confidence_score: float` (0.0 to 1.0)
  - `flags: list[dict]` (`code`, `severity`, `message`)
  - `claim_id: Optional[str]`, `vernacular_summary: str`, `audio_base64: Optional[str]`
  - `trace_spans: list[dict]` (`stage`, `duration_ms`, `status`)

## 3. FastAPI Endpoints (`backend/main.py`)
- `WS /ws/voice-intake`: Streams PCM/WebM audio from browser to Gemini Live API (`Capture Agent`), streams back Marathi/Hindi/Hinglish voice response + partial `ClaimDraft` JSON updates in real time.
- `POST /api/intake/text-or-audio`: Fallback REST endpoint (great for automated evals and reliable demo playback if mic permissions fail) accepting audio file OR transcript + optional field photo.
- `POST /api/claims/verify-and-process`: Runs `Model Armor -> ParallelAgent(Policy + Evidence) -> Memory Bank -> RiskGate -> Filing or HITL Queue -> Follow-Up Audio`. Returns full `GateDecision` + `trace_spans`.
- `GET /api/console/dashboard`: Returns KPIs (`claims_today`, `auto_filed`, `hitl_queue_count`, `avg_time_sec`), active `hitl_queue` items, recent `filed_claims`, and `taluka_clusters`.
- `POST /api/console/hitl/{claim_id}/decision`: Adjuster action (`approve`, `assign_surveyor`, `reject`) with note; updates ledger and triggers Follow-Up vernacular notice.
- `GET /api/evals/latest`: Returns latest 20-case evaluation scorecard for live display.

## 4. Two Golden Demo Flows (Must Work Flawlessly)
1. **Path A — Auto-Filed Valid Claim:**
   - Input: Farmer `R. Deshmukh`, `Gat #42` (Niphad, Nashik), `Grapes`, `Hailstorm` 18 hours ago, `60%` damage, spoken in Hinglish/Marathi + valid field photo (GPS ~110m from plot) + Open-Meteo/cached storm confirmation + Taluka cluster boost.
   - Expected Output: `AUTO_FILE`, confidence >= 0.90, Clause `§17.2` cited, Claim ID `#PMFBY-2026-XXXX`, Marathi audio receipt playable in UI.
2. **Path B — HITL Anomaly Escalation:**
   - Input: Farmer `S. Patil`, `Gat #118` (Nashik), `Onion`, `Hailstorm` yesterday + photo whose GPS is `14.2 km` away + clear skies (`0.0 mm` rain) from weather check.
   - Expected Output: `HITL_REVIEW` (confidence ~0.42), held BEFORE NCIP filing, red badges `WEATHER_GAP` + `GPS_OFFSET` + amber `PMFBY_CLAUSE §21.5`, visible immediately in Adjuster Console with Approve / Assign Surveyor / Reject buttons.