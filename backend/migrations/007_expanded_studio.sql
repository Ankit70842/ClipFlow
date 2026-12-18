CREATE TABLE studio_policy (
 id INTEGER PRIMARY KEY CHECK(id=1), config_json TEXT NOT NULL
);
INSERT INTO studio_policy VALUES(1,'{}');
CREATE TABLE studio_spend (
 request_key TEXT PRIMARY KEY, month TEXT NOT NULL, paise INTEGER NOT NULL CHECK(paise>=0),
 evidence TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE studio_slots (
 request_key TEXT PRIMARY KEY, day TEXT NOT NULL, kind TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE niche_channels (
 id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, niche TEXT NOT NULL,
 config_json TEXT NOT NULL, next_run REAL NOT NULL DEFAULT 0, created_at REAL NOT NULL
);
INSERT INTO niche_channels VALUES('scene-decoded','SceneDecoded24','Film craft and original visual explanations','{}',0,0);
CREATE TABLE research_topics (
 id TEXT PRIMARY KEY, channel_id TEXT NOT NULL REFERENCES niche_channels(id),
 fingerprint TEXT NOT NULL UNIQUE, title TEXT NOT NULL, data_json TEXT NOT NULL,
 state TEXT NOT NULL DEFAULT 'review_required', created_at REAL NOT NULL
);
CREATE TABLE original_jobs (
 job_id TEXT PRIMARY KEY REFERENCES processing_jobs(id), channel_id TEXT NOT NULL REFERENCES niche_channels(id),
 fingerprint TEXT NOT NULL UNIQUE, spec_json TEXT NOT NULL, stage TEXT NOT NULL DEFAULT 'queued',
 video_id TEXT REFERENCES generated_videos(id), error TEXT, resource_seconds REAL NOT NULL DEFAULT 0,
 created_at REAL NOT NULL
);
CREATE TABLE original_artifacts (
 video_id TEXT PRIMARY KEY REFERENCES generated_videos(id), channel_id TEXT NOT NULL REFERENCES niche_channels(id),
 manifest_json TEXT NOT NULL, metadata_json TEXT NOT NULL, qc_json TEXT NOT NULL,
 reviewed_hash TEXT, review_evidence TEXT NOT NULL DEFAULT '', reviewed_at REAL
);
CREATE TABLE opportunity_ideas (
 id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL UNIQUE, kind TEXT NOT NULL,
 title TEXT NOT NULL, data_json TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE social_connections (
 id TEXT PRIMARY KEY, channel_id TEXT NOT NULL REFERENCES niche_channels(id),
 platform TEXT NOT NULL, target_id TEXT NOT NULL, credential_ref TEXT NOT NULL,
 config_json TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'unverified',
 checked_at REAL, last_error TEXT, UNIQUE(platform,target_id)
);
CREATE TABLE social_outbox (
 id TEXT PRIMARY KEY, connection_id TEXT NOT NULL REFERENCES social_connections(id),
 video_id TEXT NOT NULL REFERENCES generated_videos(id), format TEXT NOT NULL,
 due_at REAL NOT NULL, status TEXT NOT NULL DEFAULT 'dry_run',
 data_json TEXT NOT NULL, external_id TEXT, last_error TEXT, created_at REAL NOT NULL,
 UNIQUE(connection_id,video_id,format)
);
CREATE TABLE studio_reports (
 period TEXT PRIMARY KEY, data_json TEXT NOT NULL, sent_at REAL, created_at REAL NOT NULL
);
CREATE TABLE studio_runs (
 key TEXT PRIMARY KEY, next_run REAL NOT NULL DEFAULT 0, state_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE youtube_pending_app (
 id INTEGER PRIMARY KEY CHECK(id=1), credential_ref TEXT NOT NULL,
 project_id TEXT NOT NULL, imported_at REAL NOT NULL
);
ALTER TABLE youtube_connections ADD COLUMN app_ref TEXT;
ALTER TABLE youtube_connections ADD COLUMN account_email TEXT;
UPDATE youtube_connections SET app_ref=(SELECT credential_ref FROM youtube_app WHERE id=1);
