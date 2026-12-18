CREATE TABLE maintenance_jobs (
 job_id TEXT PRIMARY KEY REFERENCES processing_jobs(id) ON DELETE CASCADE,
 task TEXT NOT NULL CHECK(task IN ('platform_audio','creative_research')),
 payload_json TEXT NOT NULL, progress_json TEXT NOT NULL DEFAULT '{}',
 result_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE creative_creators (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, platform TEXT NOT NULL,
 source_url TEXT NOT NULL, profile_json TEXT NOT NULL,
 provider_channel_id TEXT, verified_at REAL
);
CREATE TABLE creative_cases (
 id TEXT PRIMARY KEY, creator_id TEXT NOT NULL REFERENCES creative_creators(id),
 source_url TEXT NOT NULL UNIQUE, title TEXT NOT NULL,
 evidence_json TEXT NOT NULL, analysis_json TEXT NOT NULL, observed_at REAL NOT NULL
);
CREATE TABLE creative_studies (
 job_id TEXT PRIMARY KEY REFERENCES maintenance_jobs(job_id) ON DELETE CASCADE,
 summary_json TEXT NOT NULL, output_path TEXT NOT NULL, completed_at REAL NOT NULL
);
