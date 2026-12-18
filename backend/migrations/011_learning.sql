CREATE TABLE learning_memory (
 id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, kind TEXT NOT NULL,
 subject TEXT NOT NULL, data_json TEXT NOT NULL, created_at REAL NOT NULL,
 UNIQUE(channel_id,kind,subject)
);
CREATE TABLE learning_events (
 id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, kind TEXT NOT NULL,
 subject TEXT NOT NULL, data_json TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE learning_strategies (
 id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, parent_id TEXT REFERENCES learning_strategies(id),
 state TEXT NOT NULL CHECK(state IN ('active','candidate','retired','rejected')),
 config_json TEXT NOT NULL, evidence_json TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE UNIQUE INDEX learning_one_active ON learning_strategies(channel_id) WHERE state='active';
CREATE TABLE learning_experiments (
 id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, control_id TEXT NOT NULL REFERENCES learning_strategies(id),
 candidate_id TEXT NOT NULL REFERENCES learning_strategies(id), parameter TEXT NOT NULL,
 state TEXT NOT NULL DEFAULT 'running', result_json TEXT NOT NULL DEFAULT '{}', created_at REAL NOT NULL
);
CREATE UNIQUE INDEX learning_one_experiment ON learning_experiments(channel_id) WHERE state='running';
CREATE TABLE learning_decisions (
 job_id TEXT PRIMARY KEY REFERENCES original_jobs(job_id), channel_id TEXT NOT NULL,
 strategy_id TEXT NOT NULL REFERENCES learning_strategies(id), experiment_id TEXT REFERENCES learning_experiments(id),
 arm TEXT NOT NULL, context_json TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE learning_evaluations (
 video_id TEXT PRIMARY KEY REFERENCES generated_videos(id), content_hash TEXT NOT NULL,
 data_json TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE learning_outcomes (
 video_id TEXT NOT NULL REFERENCES generated_videos(id), platform TEXT NOT NULL,
 connection_id TEXT NOT NULL, external_id TEXT NOT NULL, strategy_id TEXT NOT NULL REFERENCES learning_strategies(id),
 data_json TEXT NOT NULL, captured_at REAL NOT NULL,
 PRIMARY KEY(platform,connection_id,external_id)
);
CREATE TABLE learning_resources (
 job_id TEXT PRIMARY KEY REFERENCES original_jobs(job_id), data_json TEXT NOT NULL, updated_at REAL NOT NULL
);
