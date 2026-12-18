CREATE TABLE job_notifications (
 job_id TEXT NOT NULL REFERENCES processing_jobs(id) ON DELETE CASCADE, event TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
 channel TEXT, last_error TEXT, updated_at REAL NOT NULL DEFAULT 0,
 PRIMARY KEY(job_id,event)
);
CREATE TABLE download_jobs (
 job_id TEXT PRIMARY KEY REFERENCES processing_jobs(id) ON DELETE CASCADE, url TEXT NOT NULL,
 expected_bytes INTEGER NOT NULL, sha256 TEXT NOT NULL, evidence TEXT NOT NULL,
 received_bytes INTEGER NOT NULL DEFAULT 0, output_path TEXT NOT NULL
);
