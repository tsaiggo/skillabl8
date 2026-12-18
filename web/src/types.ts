export type TrackId = "knowledge" | "workflow" | "visual" | "prose" | "tooling" | "meta";

export type DecisionAction =
  | "keep"
  | "install"
  | "retire"
  | "remove"
  | "review"
  | "skip"
  | "ship_v2"
  | "keep_v1"
  | "retire_both";

export type Language = "zh" | "en";

export interface WorkbenchConfig {
  default_agent: "codex" | "claude" | "api";
  default_models: string[];
  default_judge_model: string;
  default_generator_model: string;
  default_provider: "" | "openai" | "anthropic" | "gemini" | "openai-compat";
  default_base_url: string;
  default_retries: number;
  default_runs: number;
  language: Language;
}

export interface TaskDelta {
  task_id: string;
  baseline_passes: number;
  enabled_passes: number;
  complete_pairs: number;
  delta: number | null;
}

export interface JudgePublic {
  status: "plan" | "complete" | "partial" | "invalid";
  model?: string;
  resolved_model?: string | null;
  pairs?: number;
  scored_pairs?: number;
  pending_pairs?: number;
  uncertain_pairs?: number;
  disagreements?: number;
  generator_overlap?: boolean | null;
  error?: string | null;
}

export interface ModelResult {
  action: DecisionAction;
  effect: string;
  confidence: string;
  evidence_basis: string;
  internalized: boolean;
  reason: string;
  baseline_rate: number | null;
  enabled_rate: number | null;
  target_delta: number | null;
  p_value: number | null;
  task_wins: number;
  task_losses: number;
  ties: number;
  verified_reads: number;
  partial_reads: number;
  not_observed_reads: number;
  total_reads: number;
  control_regressions?: number;
  tokens_delta: number | null;
  latency_delta_ms: number | null;
  tasks: TaskDelta[];
}

export interface MatrixCell extends ModelResult {
  run_id: string;
  created: string;
  track: TrackId;
  skill_sha256: string;
  suite_sha256: string;
  suite_source: string;
  suite_targets?: number;
  suite_controls?: number;
  runs?: number;
  benchmark_id?: string | null;
  evaluators?: string[];
  agent: string;
  has_manual_tasks: boolean;
  has_saved_review: boolean;
  has_saved_judge: boolean;
  judge: JudgePublic | null;
}

export interface PublicRun {
  id: string;
  created: string;
  skill: string;
  skill_sha256: string;
  suite_sha256: string;
  suite_source: string;
  suite_targets?: number;
  suite_controls?: number;
  runs?: number;
  benchmark_id?: string | null;
  evaluators?: string[];
  track: TrackId;
  purpose: string;
  agent: string;
  models: string[];
  status: string;
  expected: number;
  recorded: number;
  has_manual_tasks: boolean;
  has_saved_review: boolean;
  has_saved_judge: boolean;
  judge: JudgePublic | null;
  model_results: Record<string, ModelResult>;
}

export interface TrackSummary {
  id: TrackId;
  title: string;
  internalization_risk: string;
  skills_count: number;
  cells_count: number;
  keep_cells: number;
  retire_cells: number;
  remove_cells: number;
  review_cells: number;
  avg_delta: number | null;
}

export interface TrackSpec {
  id: TrackId;
  title: string;
  description: string;
  internalization_risk: string;
  default_modality: string;
  recommended_evaluators: string[];
}

export interface BenchmarkSpec {
  id: string;
  track?: TrackId;
  description: string;
  targets: number;
  controls: number;
  evaluators?: string[];
}

export interface CompareCandidate {
  from_run: string;
  to_run: string;
  v1_skill: string;
  v2_skill: string;
  v1_sha256: string;
  v2_sha256: string;
  suite_sha256: string;
  models: string[];
}

export interface CompareModelRow {
  action: DecisionAction;
  confidence: string;
  evidence_basis: string;
  reason: string;
  baseline_rate: number | null;
  v1_rate: number | null;
  v2_rate: number | null;
  v2_vs_v1_delta: number | null;
  read_rate_v1: number | null;
  read_rate_v2: number | null;
  tokens_delta_v2_vs_v1?: number | null;
  latency_delta_ms_v2_vs_v1?: number | null;
  improved_tasks: string[];
  regressed_tasks: string[];
  unchanged_tasks: string[];
}

export interface CompareReport {
  v1_run_id: string;
  v2_run_id: string;
  v1_skill: string;
  v2_skill: string;
  shared_baseline: boolean;
  warnings: string[];
  models: string[];
  comparisons: Record<string, CompareModelRow>;
}

export interface EnvironmentStatus {
  codex_cli: boolean;
  claude_cli: boolean;
  visual_browser: boolean;
  docker_sandbox: boolean;
  docker_version: string | null;
  local_sandbox: boolean;
  credentials?: {
    codex_api_key: boolean;
    anthropic_api_key: boolean;
    gemini_api_key: boolean;
    compat_api_key: boolean;
    compat_base_url: boolean;
  };
}

export interface WorkbenchSnapshot {
  version: number;
  kpis: {
    total_runs: number;
    unreadable_runs: number;
    skills_count: number;
    models_count: number;
    keep_cells: number;
    retire_cells: number;
    remove_cells: number;
    review_cells: number;
    pending_blind_runs: number;
    judged_runs: number;
  };
  tracks: TrackSpec[];
  track_summary: TrackSummary[];
  skill_tracks: Record<string, TrackId>;
  skills: string[];
  models: string[];
  matrix: Record<string, Record<string, MatrixCell>>;
  runs: PublicRun[];
  compare_candidates: CompareCandidate[];
  precomputed_compares: CompareReport[];
  benchmarks: BenchmarkSpec[];
  environment?: EnvironmentStatus;
}

export interface BootPayload {
  live: boolean;
  lan: boolean;
  authorized: boolean;
  snapshot: WorkbenchSnapshot;
  config?: WorkbenchConfig;
}

export interface InstalledSkill {
  name: string;
  description: string;
  path: string;
  sha256: string;
  track: TrackId;
  tracks: TrackId[];
  author_evals_count: number;
  matched_packs: string[];
  has_external_deps: boolean;
}

export interface CapabilityBrief {
  domain: string;
  track: TrackId;
  tracks: TrackId[];
  modality: "text" | "visual";
  core_capabilities: string[];
  out_of_scope_hints: string[];
  blinded_from: string[];
}

export interface CheckPreview {
  skill: string;
  sha256: string;
  track: TrackId;
  tracks: TrackId[];
  source: "benchmark" | "author" | "universal";
  suite_source: string;
  ready: boolean;
  reason: string;
  packs: string[];
  targets: number;
  controls: number;
  manual: number;
  tasks: number;
  models: string[];
  runs: number;
  trials: number;
  synthesis_calls: number;
  brief: CapabilityBrief | null;
  has_external_deps: boolean;
  formula: string;
}

export interface CheckEvent {
  time: string;
  kind: string;
  message: string;
  status?: string;
  model?: string;
  task_id?: string;
  arm?: string;
}

export interface ActiveCheckJob {
  state: "idle" | "running" | "complete" | "cancelled" | "failed";
  stage: string;
  completed: number;
  total: number;
  run_id: string | null;
  skill: string | null;
  source: string;
  models: string[];
  error: string | null;
  trials: number;
  cancelling: boolean;
  events: CheckEvent[];
}

export interface JudgePreview {
  run_id: string;
  model: string;
  pairs: number;
  visual_pairs: number;
  calls_needed: number;
  overlaps: string[];
  generator_overlap: boolean | null;
  status: string;
  ready: boolean;
}

export interface ActiveJudgeJob {
  state: "idle" | "running" | "complete" | "failed";
  completed: number;
  total: number;
  run_id: string | null;
  model: string | null;
  error: string | null;
  summary: JudgePublic | null;
}

export interface BlindSide {
  answer: string;
  passed: boolean | null;
}

export interface BlindPairItem {
  pair_id: string;
  prompt: string;
  modality: "text" | "visual";
  criteria: string[];
  A: BlindSide;
  B: BlindSide;
}

export interface VisualCapture {
  metrics: { width: number; height: number; horizontal_overflow: number };
  data_url: string;
}

export interface BlindPairsResponse {
  run_id: string;
  skill: string;
  renderer: string | null;
  render_error: string | null;
  pairs: BlindPairItem[];
  renders: Record<
    string,
    {
      A?: { status: string; captures: VisualCapture[] };
      B?: { status: string; captures: VisualCapture[] };
    }
  >;
}

export interface ExpectSummary {
  evaluators: string[];
  manual: boolean;
  criteria: string[];
  answer?: string;
  contains?: string[];
  files?: string[];
  command?: string;
}

export interface TrialEvidence {
  passed: boolean | null;
  answer: string | null;
  checks: Record<string, boolean>;
  input_tokens: number | null;
  output_tokens: number | null;
  elapsed_ms: number | null;
  skill_read: string;
  skill_read_evidence: string | null;
  error: string | null;
  sandbox?: {
    backend: string;
    exit_code: number | null;
    passed: boolean;
    timed_out: boolean;
  };
}

export interface CaseEvidenceResponse {
  run_id: string;
  skill: string;
  skill_sha256: string;
  track: TrackId;
  agent: string;
  model: string;
  task_id: string;
  kind: string;
  prompt: string;
  expect: ExpectSummary;
  suite_source: string;
  suite_targets: number;
  suite_controls: number;
  runs: number;
  benchmark_id: string | null;
  evaluators: string[];
  pairs: Array<{
    repeat: number;
    baseline: TrialEvidence | null;
    enabled: TrialEvidence | null;
  }>;
}

export interface SuiteOverviewTask {
  task_id: string;
  kind: string;
  prompt: string;
  expect: ExpectSummary;
  per_model: Record<
    string,
    { baseline_passes: number; enabled_passes: number; complete_pairs: number }
  >;
}

export interface SuiteOverviewResponse {
  run_id: string;
  skill: string;
  skill_sha256: string;
  suite_sha256: string;
  suite_source: string;
  track: TrackId;
  agent: string;
  models: string[];
  suite_targets: number;
  suite_controls: number;
  runs: number;
  benchmark_id: string | null;
  evaluators: string[];
  tasks: SuiteOverviewTask[];
}
