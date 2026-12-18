-- foreign-key-preserving table rebuild
CREATE TABLE generated_videos_new (
 id TEXT PRIMARY KEY, source_clip_id TEXT NOT NULL REFERENCES source_clips(id),
 job_id TEXT NOT NULL UNIQUE REFERENCES processing_jobs(id), content_hash TEXT NOT NULL UNIQUE,
 media_path TEXT NOT NULL UNIQUE, commentary_text TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','reviewed','approved')),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
INSERT INTO generated_videos_new SELECT * FROM generated_videos;
DROP TABLE generated_videos;
ALTER TABLE generated_videos_new RENAME TO generated_videos;
CREATE TABLE campaigns (
 id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, config_json TEXT NOT NULL,
 active INTEGER NOT NULL DEFAULT 0 CHECK(active IN(0,1)), created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX one_active_campaign ON campaigns(active) WHERE active=1;
CREATE TABLE render_jobs (
 job_id TEXT PRIMARY KEY REFERENCES processing_jobs(id), candidate_id TEXT NOT NULL UNIQUE REFERENCES candidate_tasks(id),
 campaign_id TEXT NOT NULL REFERENCES campaigns(id), template_json TEXT NOT NULL,
 stage TEXT NOT NULL DEFAULT 'queued', report_json TEXT NOT NULL DEFAULT '{}',
 metadata_json TEXT NOT NULL DEFAULT '{}', updated_at TEXT NOT NULL
);
CREATE TABLE video_artifacts (
 video_id TEXT PRIMARY KEY REFERENCES generated_videos(id), campaign_id TEXT NOT NULL REFERENCES campaigns(id),
 metadata_json TEXT NOT NULL, qc_json TEXT NOT NULL, transcript_json TEXT NOT NULL,
 encoder TEXT NOT NULL, processing_seconds REAL NOT NULL, created_at TEXT NOT NULL
);
