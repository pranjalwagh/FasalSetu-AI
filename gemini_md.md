# FasalSetu AI — Antigravity Workspace Rules & Invariants

You are building **FasalSetu AI**, a voice-first multi-agent field claims platform for India's PMFBY crop insurance built on **Google Cloud & Gemini Enterprise** (PS 02: Voice-Driven Agentic Workflow Automation).

Read `SPEC.md` for schemas/APIs and `TASKS.md` for the phased build plan before writing code. Also inspect `ENV_SETUP.md`, `POLICY_RULES.md`, `MOCK_POLICIES.md`, `PMFBY_GUIDELINES.md`, and `EVAL_CASES.md` to create the required config, domain-pack, and evaluation files.

## Non-Negotiable Architecture Rules
1. **Horizontal Core, Pluggable Domain Pack:**
   - All domain-specific rules, mock registries, and policy documents live strictly inside `domain_packs/pmfby_agri/`.
   - Core orchestration, risk gating, memory, and observability in `backend/core/` must read `policy.yaml` dynamically and never hardcode PMFBY thresholds.
2. **Google ADK Multi-Agent Rules (CRITICAL — Avoid Runtime Crashes):**
   - Use **Python 3.11+** and `google-adk[mcp]`.
   - **Live Streaming Constraint:** In Google ADK, `ParallelAgent` and `LoopAgent` raise `NotImplementedError` under `run_live()`. Keep **Capture Agent** (Gemini Live bidirectional voice) separate from the verification pipeline. Once slots are extracted and confirmed, invoke the `ParallelAgent` (`Policy-Check Agent` + `Evidence Agent`) via `Runner.run_async()`.
   - **MCP Production Constraint:** Always define `McpToolset` **synchronously** in `agent.py` (never inside an async factory), always set an explicit `tool_filter=[...]`, and set `timeout=5` on connection params.
   - Every ADK agent folder MUST include an `__init__.py` exporting `agent` so `adk web` and Cloud Run discover it properly.
3. **Enterprise Governance & Safety (Zero Silent Auto-Filing):**
   - Never let an LLM directly write to the claims ledger. Every claim must pass through the deterministic `RiskGate` (`backend/core/risk_gate.py`) evaluated against `domain_packs/pmfby_agri/policy.yaml`.
   - Any claim that fails the 72-hour window (for localised/post-harvest perils), has GPS offset > 5 km, contradicts historical weather, fails 7/12 crop match, has confidence < 0.80, or triggers a prompt-injection/tampering flag MUST be held in `hitl_queue` (Firestore/local JSON fallback) and NEVER auto-filed.
   - Run all untrusted text/audio transcripts through the Model Armor wrapper (`backend/core/guardrails.py`) before agent execution (with a deterministic local regex/policy fallback if Model Armor API is disabled locally).
4. **Cost Guardrails ($100 GCP Credit Cap):**
   - Default to `GEMINI_MODEL` (`gemini-2.5-flash`) from `.env` for reasoning and vision. Never hardcode Pro models.
   - Always deploy Cloud Run with `--min-instances=0 --max-instances=2 --memory=1Gi`.
   - Use the free **Open-Meteo Historical Weather API** (no API key required) for real weather verification.
   - Support a `USE_LOCAL_EMULATOR=true` flag so local dev uses JSON/SQLite fallbacks instead of burning Firestore/Vertex credits during UI iteration.
5. **Observability & Demo Reliability:**
   - Emit structured OpenTelemetry spans (`capture`, `policy_rag`, `evidence_vision_weather`, `risk_gate`, `filing`) and return a clean `trace_summary` array in the API response so the React Adjuster Console renders live latency bars.
   - Never invent fake weather data when online; call Open-Meteo first and only fall back to deterministic cached weather fixtures if offline/timed out.
6. **Code Quality:**
   - Use **Pydantic v2** for all schemas (`ClaimDraft`, `PolicyResult`, `EvidenceResult`, `GateDecision`, `ClaimRecord`).
   - Frontend: React + Vite + Tailwind CSS matching the dual-view mockup (Farmer Field Mobile PWA + Insurer HITL Adjuster Console).
   - Provide clean Windows PowerShell commands (`$env:...`) when suggesting terminal commands.