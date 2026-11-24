CREATE TABLE discovery_settings (
 id INTEGER PRIMARY KEY CHECK(id=1), config_json TEXT NOT NULL, updated_at TEXT NOT NULL
);
INSERT INTO discovery_settings VALUES(1,'{}',CURRENT_TIMESTAMP);
CREATE TABLE discovery_providers (
 id TEXT PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN(0,1)),
 mode TEXT NOT NULL, interval_seconds INTEGER NOT NULL DEFAULT 1800 CHECK(interval_seconds>=300),
 next_run REAL NOT NULL DEFAULT 0, backoff_until REAL NOT NULL DEFAULT 0,
 health TEXT NOT NULL DEFAULT 'ready', last_error TEXT, last_success REAL,
 cursor TEXT, config_json TEXT NOT NULL DEFAULT '{}', updated_at TEXT NOT NULL
);
INSERT INTO discovery_providers(id,enabled,mode,updated_at) VALUES
 ('synthetic',1,'synthetic',CURRENT_TIMESTAMP),('local',1,'local',CURRENT_TIMESTAMP),
 ('submissions',0,'submission',CURRENT_TIMESTAMP),('twitch',0,'offline adapter',CURRENT_TIMESTAMP),
 ('youtube',0,'offline adapter',CURRENT_TIMESTAMP),('kick',0,'offline adapter',CURRENT_TIMESTAMP);
ALTER TABLE processing_jobs ADD COLUMN operation TEXT NOT NULL DEFAULT 'demo' CHECK(operation IN('demo','discovery'));
ALTER TABLE processing_jobs ADD COLUMN provider_id TEXT REFERENCES discovery_providers(id);
CREATE INDEX jobs_provider ON processing_jobs(provider_id,status);
CREATE UNIQUE INDEX one_discovery_active ON processing_jobs(provider_id) WHERE operation='discovery' AND status IN('pending','running','retry_scheduled');
CREATE TABLE creator_profiles (
 streamer_id TEXT PRIMARY KEY REFERENCES streamers(id), provider_id TEXT NOT NULL REFERENCES discovery_providers(id),
 category TEXT NOT NULL, language TEXT NOT NULL, audience INTEGER, last_active REAL,
 frequency REAL, growth REAL, suitability REAL NOT NULL DEFAULT 0.5,
 creator_score REAL NOT NULL DEFAULT 0, provenance TEXT NOT NULL,
 updated_at TEXT NOT NULL
);
CREATE INDEX creator_filters ON creator_profiles(category,language,creator_score DESC);
CREATE TABLE creator_rights (
 streamer_id TEXT PRIMARY KEY REFERENCES streamers(id), permission_id TEXT REFERENCES content_permissions(id),
 status TEXT NOT NULL DEFAULT 'unknown' CHECK(status IN('unknown','permission_required','permission_requested','authorized','denied','expired','revoked')),
 platforms_json TEXT NOT NULL DEFAULT '[]', restrictions TEXT NOT NULL DEFAULT '',
 attribution TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL
);
CREATE TABLE discovered_metadata (
 clip_id TEXT PRIMARY KEY REFERENCES source_clips(id), provider_id TEXT NOT NULL REFERENCES discovery_providers(id),
 canonical_url TEXT, fingerprint TEXT NOT NULL, duration REAL, published_at REAL,
 views INTEGER, likes INTEGER, comments INTEGER, previous_views INTEGER, previous_observed REAL,
 observed_at REAL NOT NULL, velocity REAL, category TEXT NOT NULL, language TEXT NOT NULL,
 reliability REAL NOT NULL, provenance TEXT NOT NULL, local_path TEXT, file_size INTEGER NOT NULL DEFAULT 0,
 available INTEGER NOT NULL DEFAULT 1, saturation REAL NOT NULL DEFAULT 0,
 score REAL NOT NULL DEFAULT 0 CHECK(score BETWEEN 0 AND 100), explanation_json TEXT NOT NULL DEFAULT '{}',
 selection_status TEXT NOT NULL DEFAULT 'observed', duplicate_count INTEGER NOT NULL DEFAULT 0,
 updated_at TEXT NOT NULL
);
CREATE INDEX discovery_ranking ON discovered_metadata(score DESC,clip_id);
CREATE INDEX discovery_filters ON discovered_metadata(category,language,provider_id);
CREATE TABLE duplicate_identities (
 identity TEXT PRIMARY KEY, clip_id TEXT NOT NULL REFERENCES source_clips(id),
 first_seen REAL NOT NULL, last_seen REAL NOT NULL, sightings INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX duplicate_clip ON duplicate_identities(clip_id);
CREATE TABLE candidate_tasks (
 id TEXT PRIMARY KEY, clip_id TEXT NOT NULL UNIQUE REFERENCES source_clips(id),
 status TEXT NOT NULL CHECK(status IN('queued','blocked','cancelled','processed')),
 lane TEXT NOT NULL CHECK(lane IN('synthetic','real')),
 reason TEXT NOT NULL, reserved_bytes INTEGER NOT NULL DEFAULT 0,
 processing_seconds REAL NOT NULL DEFAULT 0, selected_day TEXT NOT NULL,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX candidate_daily ON candidate_tasks(selected_day,status);
CREATE TABLE discovery_runs (
 id TEXT PRIMARY KEY, job_id TEXT REFERENCES processing_jobs(id) ON DELETE SET NULL,
 provider_id TEXT NOT NULL REFERENCES discovery_providers(id), status TEXT NOT NULL,
 pages INTEGER NOT NULL DEFAULT 0, discovered INTEGER NOT NULL DEFAULT 0, duplicates INTEGER NOT NULL DEFAULT 0,
 selected INTEGER NOT NULL DEFAULT 0, started_at REAL NOT NULL, finished_at REAL, error_code TEXT
);
CREATE TABLE discovery_events (
 id TEXT PRIMARY KEY, provider_id TEXT, event TEXT NOT NULL, details_json TEXT NOT NULL,
 created_at REAL NOT NULL
);
CREATE TABLE local_file_cache (
 path TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, ctime_ns INTEGER NOT NULL,
 digest TEXT NOT NULL, seen_at REAL NOT NULL
);
CREATE TABLE discovery_config_audit (
 id TEXT PRIMARY KEY, changed_at REAL NOT NULL, summary TEXT NOT NULL
);
