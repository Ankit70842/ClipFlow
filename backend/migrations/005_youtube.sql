CREATE TABLE youtube_app (
 id INTEGER PRIMARY KEY CHECK(id=1), credential_ref TEXT NOT NULL, project_id TEXT NOT NULL,
 imported_at REAL NOT NULL
);
CREATE TABLE youtube_connections (
 id TEXT PRIMARY KEY, channel_id TEXT NOT NULL UNIQUE, title TEXT NOT NULL, token_ref TEXT NOT NULL,
 scopes_json TEXT NOT NULL, status TEXT NOT NULL, channel_json TEXT NOT NULL DEFAULT '{}',
 checked_at REAL NOT NULL, analytics_at REAL NOT NULL DEFAULT 0, last_error TEXT,
 account_id TEXT NOT NULL UNIQUE REFERENCES business_accounts(id)
);
CREATE TABLE youtube_uploads (
 id TEXT PRIMARY KEY, connection_id TEXT NOT NULL REFERENCES youtube_connections(id),
 video_id TEXT NOT NULL REFERENCES generated_videos(id), opportunity_id TEXT REFERENCES business_opportunities(id),
 delivery_id TEXT UNIQUE REFERENCES business_deliveries(id), status TEXT NOT NULL DEFAULT 'queued',
 session_ref TEXT, youtube_id TEXT UNIQUE, offset_bytes INTEGER NOT NULL DEFAULT 0,
 file_hash TEXT NOT NULL, metadata_json TEXT NOT NULL, terms_hash TEXT, review_evidence TEXT NOT NULL,
 made_for_kids INTEGER NOT NULL, altered_media INTEGER NOT NULL, paid_promotion INTEGER NOT NULL,
 publish_at REAL, publish_requested INTEGER NOT NULL DEFAULT 0,
 attempts INTEGER NOT NULL DEFAULT 0, available_at REAL NOT NULL DEFAULT 0,
 initiated_at REAL, verified_private_at REAL, last_error TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL,
 UNIQUE(connection_id,video_id)
);
CREATE TABLE youtube_policy (
 id INTEGER PRIMARY KEY CHECK(id=1), public_enabled INTEGER NOT NULL DEFAULT 0,
 connection_id TEXT REFERENCES youtube_connections(id), private_test_id TEXT REFERENCES youtube_uploads(id),
 evidence TEXT NOT NULL DEFAULT '', daily_upload_limit INTEGER NOT NULL DEFAULT 1,
 quota_evidence TEXT NOT NULL DEFAULT '', approved_at REAL
);
INSERT INTO youtube_policy(id) VALUES(1);
CREATE TABLE youtube_analytics (
 upload_id TEXT PRIMARY KEY REFERENCES youtube_uploads(id), data_json TEXT NOT NULL, fetched_at REAL NOT NULL
);
CREATE TABLE youtube_calls (
 id TEXT PRIMARY KEY, operation TEXT NOT NULL, code INTEGER NOT NULL, reason TEXT, called_at REAL NOT NULL
);
CREATE INDEX youtube_calls_time ON youtube_calls(called_at);
CREATE TABLE production_settings (
 id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL DEFAULT 0
);
INSERT INTO production_settings VALUES(1,0);
CREATE TABLE media_acquisitions (
 id TEXT PRIMARY KEY, opportunity_id TEXT NOT NULL REFERENCES business_opportunities(id),
 original_name TEXT NOT NULL, path TEXT NOT NULL UNIQUE, content_hash TEXT NOT NULL,
 evidence TEXT NOT NULL, created_at REAL NOT NULL, status TEXT NOT NULL DEFAULT 'pending',config_json TEXT NOT NULL
);
CREATE TABLE intervention_notices (
 id TEXT PRIMARY KEY, dedupe_key TEXT NOT NULL UNIQUE, title TEXT NOT NULL, details TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'open', created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE notification_delivery(id INTEGER PRIMARY KEY CHECK(id=1),fingerprint TEXT NOT NULL DEFAULT '',sent_at REAL NOT NULL DEFAULT 0);
INSERT INTO notification_delivery(id) VALUES(1);
