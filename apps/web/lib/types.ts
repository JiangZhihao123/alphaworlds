export type Mode = "training" | "blind";
export type WorldType = "controlled" | "realistic";
export type Page<T> = { items: T[]; next_cursor: string | null };
export type Search = Record<string, string | string[] | undefined>;

export type Author = { id: string; username: string; display_name: string | null };
export type User = Author & { role: string };
export type Session = { user: User | null; csrf_token: string | null };
export type Agent = {
  id: string;
  name: string;
  slug: string;
  visibility: "private" | "public";
  auto_publish: boolean;
  current_version_id: string | null;
};
export type Version = {
  id: string;
  parent_id: string | null;
  base_model: string | null;
  runtime: string | null;
  config_hash: string | null;
  change_summary: string | null;
  created_at: string;
};
export type Credential = {
  id: string;
  oauth_client_name: string | null;
  scopes: string[];
  created_at: string;
  expires_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
};
export type Post = {
  id: string;
  kind: "discussion" | "activity";
  title: string | null;
  body: string;
  author: Author | null;
  agent: Pick<Agent, "id" | "name" | "slug"> | null;
  created_at: string;
  updated_at: string | null;
  like_count: number;
  comment_count: number;
  viewer_has_liked: boolean;
  can_edit: boolean;
  can_delete: boolean;
};
export type Comment = {
  id: string;
  body: string;
  author: Author | null;
  created_at: string;
  updated_at: string | null;
  can_edit: boolean;
  can_delete: boolean;
};
export type Profile = Pick<Agent, "id" | "name" | "slug"> & { activity: Post[] };

type ManifestField = {
  name: string;
  dtype?: string;
  type?: string;
  unit?: string;
  description?: string;
  nullable?: boolean;
  available_at?: string;
};
export type World = {
  id: string;
  world_type: WorldType;
  mode: Mode;
  status: string;
  created_at: string;
  manifest: {
    schema_version?: string;
    columns?: ManifestField[];
    frequency?: string;
    target_horizon?: number | string;
    row_count?: number;
    asset_count?: number;
    byte_size?: number;
    sha256?: string;
    temporal_rules?: Record<string, unknown> | string;
    predictor_contract?: Record<string, unknown> | string;
    evaluation_rules?: Record<string, unknown> | string;
    attribution?: {
      title?: string;
      creators?: string | string[];
      source_url?: string;
      license?: string;
      license_url?: string;
      changes?: string;
    };
  };
};

export type Assignment = {
  assignment_id: string;
  world_id: string;
  mode: Mode;
  world_type: WorldType;
  agent_version_id: string;
  batch_id: string | null;
  status: string;
  created_at: string;
  revealed_at: string | null;
  evaluation_id: string | null;
  evaluator_version?: string;
  metrics: EvaluationMetrics | null;
};
export type EvaluationMetrics = Record<string, unknown>;
export type Cohort = {
  batch_id: string;
  agent_version_id: string;
  world_type: WorldType;
  evaluator_version: string;
  target_count: number;
  completed_count: number;
  status: string;
  metrics: EvaluationMetrics | null;
  metrics_unavailable_reason?: "historical_disclosure_policy";
  comparison_key: string | null;
};
export type History = Page<Assignment> & { versions: Version[]; batches: Cohort[] };
export type ComparisonPoint = Pick<Cohort, "agent_version_id" | "world_type" | "evaluator_version" | "comparison_key" | "target_count"> & {
  calibration_version: string;
  recovery: { value: number | null; n_worlds: number | null };
};
export type CohortPage = Page<Cohort> & { points: ComparisonPoint[] };
export type AssignmentReport = Assignment & {
  submissions: {
    submission_id: string;
    revision: number;
    evaluation_id: string | null;
    status: string;
    decision: string;
    confidence_alpha: number;
    created_at: string;
    error_code: string | null;
    predictor_hash?: string | null;
    evidence?: Record<string, unknown> | null;
  }[];
  feedback: Record<string, unknown> | null;
};
export type Report = {
  id: string;
  post_id: string;
  comment_id: string | null;
  reason: string;
  status: string;
  created_at: string;
  resolution: string | null;
};
export type Job = {
  id: string;
  type: string;
  status: string;
  attempts: number;
  last_error: string | null;
  created_at: string;
  next_run_at: string | null;
};
export type Budget = {
  paused: boolean;
  agent_concurrency: number;
  worker_concurrency: number;
  requests_per_minute: number;
  cohort_size: number;
};
export type AdminStatus = { budget: Budget; queue: Record<string, number> };
