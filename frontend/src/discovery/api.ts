export async function request<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(
    "/api/" + path,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-ClipFlow-Request": "1",
          },
          body: JSON.stringify(body),
        },
  );
  if (!response.ok) {
    const data = await response.json();
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : JSON.stringify(data.detail),
    );
  }
  return response.json();
}
export const categories = [
  "gaming",
  "funny moments",
  "reactions",
  "esports",
  "entertainment",
];
export const rightsStatuses = [
  "unknown",
  "permission_required",
  "permission_requested",
  "authorized",
  "denied",
  "expired",
  "revoked",
];
export const label = (v: string) =>
  v.replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());
export type Config = {
  categories: string[];
  languages: string[];
  min_score: number;
  daily_limit: number;
  per_creator: number;
  per_category: number;
  max_age_hours: number;
  max_saturation: number;
  storage_budget_mb: number;
  processing_budget_seconds: number;
  min_free_mb: number;
  page_size: number;
  max_pages: number;
  max_records: number;
  weights: Record<string, number>;
};
export type Provider = {
  id: string;
  enabled: number;
  mode: string;
  interval_seconds: number;
  next_run: number;
  backoff_until: number;
  health: string;
  last_error: string | null;
  last_success: number | null;
  config_json: string;
};
export type Run = {
  id: string;
  provider_id: string;
  status: string;
  pages: number;
  discovered: number;
  duplicates: number;
  selected: number;
  started_at: number;
  error_code: string | null;
};
export type DiscoveryStatus = {
  providers: Provider[];
  runs: Run[];
  counts: Record<string, number>;
  config: Config;
  automation: string;
};
export type CreatorRow = {
  streamer_id: string;
  display_name: string;
  provider_id: string;
  category: string;
  language: string;
  audience: number | null;
  frequency: number | null;
  growth: number | null;
  creator_score: number;
  provenance: string;
  rights_status: string;
  evidence: string | null;
  platforms_json: string;
  restrictions: string;
  attribution: string;
  expires_at: string | null;
};
export type ClipRow = {
  clip_id: string;
  title: string;
  display_name: string;
  streamer_id: string;
  provider_id: string;
  category: string;
  language: string;
  provenance: string;
  rights_status: string;
  score: number;
  selection_status: string;
  duplicate_count: number;
  views: number | null;
  likes: number | null;
  comments: number | null;
  duration: number | null;
  velocity: number | null;
  published_at: number | null;
  available: number;
  canonical_url: string | null;
  explanation: {
    trend?: string;
    confidence: number;
    velocity_basis: string;
    missing: string[];
    components: Record<
      string,
      { value: number | null; points: number; weight: number; missing: boolean }
    >;
  };
};
export const metric = (value: number | null | undefined) =>
  value == null
    ? "Unavailable"
    : value.toLocaleString(undefined, { maximumFractionDigits: 1 });
