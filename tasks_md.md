# FasalSetu AI — Phased Build Plan (`TASKS.md`)

Execute **one phase at a time** in Antigravity. Do not advance until the verification step for the current phase passes.

## Phase 1: Project Scaffold, Config & Core Deterministic Logic
- [x] Bootstrap config and domain files from `ENV_SETUP.md` (`.env.example` / `.env`), `POLICY_RULES.md` (`domain_packs/pmfby_agri/policy.yaml`), `MOCK_POLICIES.md` (`domain_packs/pmfby_agri/mock_policies.json`), `PMFBY_GUIDELINES.md` (`domain_packs/pmfby_agri/pmfby_guidelines.md`), and `EVAL_CASES.md` (`evals/eval_cases.json`).
- [x] Create `requirements.txt` (`google-adk[mcp]`, `google-genai`, `fastapi`, `uvicorn[standard]`, `pydantic>=2.7`, `pyyaml`, `httpx`, `pillow`, `exifread`, `geopy`, `opentelemetry-api`, `opentelemetry-sdk`, `google-cloud-firestore`, `google-cloud-storage`, `google-cloud-texttospeech`, `pytest`).
- [x] Implement `backend/config.py`, `backend/schemas.py`, `backend/core/guardrails.py` (Model Armor + local injection/PII fallback), `backend/core/risk_gate.py` (reads `domain_packs/pmfby_agri/policy.yaml`), `backend/core/memory_bank.py`, and `backend/core/telemetry.py`.
- [x] **Verify:** Run unit tests confirming `RiskGate` outputs `AUTO_FILE` for Path A, `HITL_REVIEW` for Path B, `BLOCKED_GUARDRAIL` for date-tampering prompt injection, and `AREA_YIELD_GUIDANCE` for widespread drought.

## Phase 2: MCP Servers (3 Modular Enterprise Tool Servers)
- [x] Build `mcp_servers/policy_registry_mcp.py` (`lookup_land_record`, `search_pmfby_clauses` using Vertex AI RAG with clean local keyword/embedding fallback over `pmfby_guidelines.md`).
- [x] Build `mcp_servers/weather_geo_mcp.py` (`verify_photo_exif_gps`, `check_historical_weather` calling real Open-Meteo Archive API with graceful timeout fallback).
- [x] Build `mcp_servers/claims_ledger_mcp.py` (`submit_ncip_claim`, `enqueue_hitl_review`, `generate_vernacular_receipt`).
- [x] **Verify:** Test every MCP tool independently via Python script or MCP Inspector.

## Phase 3: Google ADK Multi-Agent Pipeline
- [x] Build `backend/agents/capture_agent/agent.py` (Gemini Live voice + structured slot extraction in Marathi/Hindi/Hinglish + clarifying follow-up prompts for missing slots).
- [x] Build `backend/agents/verification_pipeline/agent.py` using ADK `ParallelAgent` (`policy_check_agent` + `evidence_agent` with synchronous `McpToolset` and explicit `tool_filter`) followed by deterministic `RiskGate` + `filing_agent` / `followup_agent`.
- [x] **Verify:** Run `adk web` locally (Windows: set `$env:SSL_CERT_FILE = (python -m certifi)`) and execute both Path A and Path B end-to-end.

## Phase 4: FastAPI Backend & WebSocket Bridge
- [x] Implement `backend/main.py` exposing `/ws/voice-intake`, `/api/intake/text-or-audio`, `/api/claims/verify-and-process`, `/api/console/dashboard`, `/api/console/hitl/{claim_id}/decision`, and `/api/evals/latest`.
- [x] Seed demo state with 3 pre-verified Niphad Taluka hailstorm claims in `Memory Bank` so Path A triggers the live cluster boost (`4 verified hail claims in 3 km`).
- [x] **Verify:** Test all endpoints via Swagger UI (`/docs`) and confirm live OpenTelemetry `trace_spans` return in every response.

## Phase 5: Dual-View React Frontend (Farmer PWA + Adjuster Console)
- [x] Scaffold `frontend/` with Vite + React + Tailwind CSS.
- [x] Build `FarmerFieldApp.tsx`: dark navy header, live microphone button + audio waveform visualizer + background field-noise simulator toggle + one-click sample audio/scenario buttons (backup for live demo), photo upload with EXIF preview, 2x2 extracted slot cards, Evidence Verified card, and Play Marathi Audio receipt button.
- [x] Build `AdjusterConsole.tsx`: 4 KPI tiles, red-header HITL Escalation card with `WEATHER GAP`, `GPS OFFSET`, and `PMFBY CLAUSE` pills, working `Approve` / `Assign Surveyor` / `Reject & Notify` buttons, `LiveTracePanel.tsx` (dark slate latency bars), and `ClusterMemoryCard.tsx`.
- [x] **Verify:** Complete both Demo Path A and Path B live in the browser with zero console errors.

## Phase 6: 20-Case Automated Evaluation Suite & Cloud Run Deployment
- [x] Build `evals/run_evals.py` to execute all 20 cases in `evals/eval_cases.json` and print a clean scorecard table (Vernacular Slot Accuracy, Policy Clause Precision, Fraud/HITL Guardrail Catch Rate).
- [x] Build `Dockerfile` (multi-stage: build React static bundle -> serve via FastAPI/Uvicorn on port `8080`).
- [x] Deploy to Google Cloud Run (`asia-south1`, `--min-instances=0`, `--max-instances=2`), verify live HTTPS URL, and record 90–120s demo video.