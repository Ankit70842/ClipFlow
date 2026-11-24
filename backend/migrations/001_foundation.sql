CREATE TABLE streamers (
 id TEXT PRIMARY KEY, platform TEXT NOT NULL, external_id TEXT NOT NULL,
 display_name TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 UNIQUE(platform, external_id)
);
CREATE TABLE content_permissions (
 id TEXT PRIMARY KEY, streamer_id TEXT NOT NULL REFERENCES streamers(id),
 evidence TEXT NOT NULL CHECK(length(trim(evidence)) > 0),
 commercial_reuse INTEGER NOT NULL DEFAULT 0 CHECK(commercial_reuse IN (0,1)),
 commentary_allowed INTEGER NOT NULL DEFAULT 0 CHECK(commentary_allowed IN (0,1)),
 expires_at TEXT, revoked_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 UNIQUE(streamer_id,evidence)
);
CREATE TABLE source_clips (
 id TEXT PRIMARY KEY, streamer_id TEXT NOT NULL REFERENCES streamers(id),
 permission_id TEXT REFERENCES content_permissions(id), platform TEXT NOT NULL,
 external_id TEXT NOT NULL, title TEXT NOT NULL, source_url TEXT,
 content_hash TEXT UNIQUE, synthetic INTEGER NOT NULL DEFAULT 0 CHECK(synthetic IN (0,1)),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE(platform,external_id)
);
CREATE TABLE processing_jobs (
 id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE,
 kind TEXT NOT NULL CHECK(kind IN ('demo_success','demo_fail_once','demo_fail')),
 status TEXT NOT NULL CHECK(status IN ('pending','running','completed','failed','cancelled','retry_scheduled')),
 attempts INTEGER NOT NULL DEFAULT 0, max_retries INTEGER NOT NULL DEFAULT 2 CHECK(max_retries BETWEEN 0 AND 5),
 retry_delay REAL NOT NULL DEFAULT 2 CHECK(retry_delay BETWEEN 0 AND 300),
 duration REAL NOT NULL DEFAULT 1 CHECK(duration BETWEEN 0 AND 30),
 available_at REAL NOT NULL, last_error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX jobs_ready ON processing_jobs(status,available_at);
CREATE TABLE generated_videos (
 id TEXT PRIMARY KEY, source_clip_id TEXT NOT NULL REFERENCES source_clips(id),
 job_id TEXT NOT NULL UNIQUE REFERENCES processing_jobs(id), content_hash TEXT NOT NULL UNIQUE,
 media_path TEXT NOT NULL UNIQUE, commentary_text TEXT NOT NULL CHECK(length(trim(commentary_text))>0),
 status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','reviewed','approved')),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE publishing_accounts (
 id TEXT PRIMARY KEY, platform TEXT NOT NULL, external_id TEXT NOT NULL,
 credential_ref TEXT, enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE(platform,external_id)
);
CREATE TABLE scheduled_posts (
 id TEXT PRIMARY KEY, video_id TEXT NOT NULL REFERENCES generated_videos(id),
 account_id TEXT NOT NULL REFERENCES publishing_accounts(id), scheduled_at TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','scheduled','cancelled','published','failed')),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE(video_id,account_id)
);
CREATE TABLE published_posts (
 id TEXT PRIMARY KEY, scheduled_post_id TEXT NOT NULL UNIQUE REFERENCES scheduled_posts(id),
 platform TEXT NOT NULL, external_id TEXT NOT NULL, published_at TEXT NOT NULL,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE(platform,external_id)
);
CREATE TABLE analytics_snapshots (
 id TEXT PRIMARY KEY, post_id TEXT NOT NULL REFERENCES published_posts(id),
 captured_at TEXT NOT NULL, views INTEGER NOT NULL DEFAULT 0 CHECK(views>=0),
 likes INTEGER NOT NULL DEFAULT 0 CHECK(likes>=0), created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 UNIQUE(post_id,captured_at)
);
CREATE TABLE automation_settings (
 id INTEGER PRIMARY KEY CHECK(id=1), state TEXT NOT NULL DEFAULT 'idle'
 CHECK(state IN ('idle','running','paused','emergency_stopped')),
 publishing_enabled INTEGER NOT NULL DEFAULT 0 CHECK(publishing_enabled=0),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO automation_settings(id) VALUES(1);
CREATE TABLE error_logs (
 id TEXT PRIMARY KEY, job_id TEXT REFERENCES processing_jobs(id), level TEXT NOT NULL,
 message TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX logs_created ON error_logs(created_at);
