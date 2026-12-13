export type LanguageCode = "mr" | "hi" | "hinglish" | "en";

export interface ClaimDraft {
  farmer_id: string;
  farmer_name: string;
  language: LanguageCode;
  plot_number: string;
  crop: string;
  peril: string;
  loss_date: string;
  hours_since_loss: number | null;
  estimated_damage_pct: number | null;
  days_since_harvest?: number | null;
  transcript: string;
  missing_fields: string[];
}

export interface PolicyResult {
  policy_found: boolean;
  enrolled_crop: string | null;
  crop_matches: boolean;
  plot_lat: number;
  plot_lon: number;
  claim_track: "localised_72hr" | "post_harvest_72hr" | "area_yield_cce" | "ineligible";
  within_window: boolean;
  cited_clauses: string[];
  policy_notes: string;
  policy_number?: string | null;
  farmer_name?: string | null;
  district?: string | null;
  taluka?: string | null;
  sum_insured_inr?: number | null;
}

export interface EvidenceResult {
  vision_damage_detected: boolean;
  vision_peril_match: boolean;
  vision_summary: string;
  photo_lat: number | null;
  photo_lon: number | null;
  gps_distance_km: number | null;
  weather_api_confirmed: boolean;
  weather_summary: string;
  taluka_cluster_count: number;
  cluster_boost_applied: boolean;
}

export interface GateFlag {
  code: string;
  severity: string;
  message: string;
  clause?: string;
  badge?: string;
}

export interface TraceSpan {
  stage: string;
  duration_ms: number;
  status: string;
  attributes?: Record<string, unknown>;
}

export interface VerifyClaimResponse {
  action: "AUTO_FILE" | "HITL_REVIEW" | "BLOCKED_GUARDRAIL" | "AREA_YIELD_GUIDANCE";
  confidence_score: number;
  flags: GateFlag[];
  claim_id: string | null;
  vernacular_summary: string;
  audio_base64: string | null;
  trace_spans: TraceSpan[];
  draft: ClaimDraft;
  policy_result: PolicyResult;
  evidence_result: EvidenceResult;
}

export interface IntakeResponse {
  draft: ClaimDraft;
  missing_fields: string[];
  followup_prompt: string;
  photo_path: string;
  audio_path: string;
  photo_exif: {
    exif_found: boolean;
    photo_lat: number | null;
    photo_lon: number | null;
    exif_timestamp: string | null;
    source: string;
  } | null;
}

export interface HitlQueueItem {
  claim_id: string;
  status: string;
  farmer_name?: string;
  plot_number?: string;
  crop?: string;
  enrolled_crop?: string;
  peril?: string;
  taluka?: string;
  district?: string;
  hours_since_loss?: number | null;
  estimated_damage_pct?: number | null;
  gps_distance_km?: number | null;
  weather_api_confirmed?: boolean;
  weather_summary?: string;
  vision_summary?: string;
  cited_clauses?: string[];
  confidence_score: number;
  flags: GateFlag[];
  recorded_at?: string;
  adjuster_note?: string;
}

export interface FiledClaimItem {
  claim_id: string;
  status: string;
  ncip_reference?: string;
  farmer_name?: string;
  plot_number?: string;
  crop?: string;
  peril?: string;
  taluka?: string;
  district?: string;
  confidence_score?: number;
  cited_clauses?: string[];
  recorded_at?: string;
}

export interface TalukaCluster {
  district: string;
  taluka: string;
  peril: string;
  verified_count: number;
  cluster_active: boolean;
  claim_ids: string[];
}

export interface DashboardPayload {
  claims_today: number;
  auto_filed: number;
  hitl_queue_count: number;
  avg_time_sec: number;
  hitl_queue: HitlQueueItem[];
  hitl_history?: HitlQueueItem[];
  filed_claims: FiledClaimItem[];
  taluka_clusters: TalukaCluster[];
  latest_trace_spans: TraceSpan[];
}

export interface HealthResponse {
  status: string;
  domain_pack: string;
  use_local_emulator: boolean;
  models: {
    gemini_model: string;
    gemini_live_model: string;
    embedding_model: string;
  };
}

export interface EvalCategoryScore {
  passed: number;
  total: number;
  rate_pct: number;
}

export interface EvalCaseResult {
  id: string;
  category: string;
  passed: boolean;
  expected_action: string;
  actual_action: string;
  latency_ms: number;
  reason?: string;
}

export interface EvalScorecard {
  status: string;
  generated_at?: string;
  total_cases?: number;
  cases?: number;
  passed_cases?: number;
  overall_pass_rate_pct?: number;
  avg_latency_ms?: number;
  categories?: {
    vernacular_extraction?: EvalCategoryScore;
    policy_logic?: EvalCategoryScore;
    fraud_hitl?: EvalCategoryScore;
  };
  results?: EvalCaseResult[];
}
