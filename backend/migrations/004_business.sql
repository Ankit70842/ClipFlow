CREATE TABLE business_opportunities (
 id TEXT PRIMARY KEY, marketplace TEXT NOT NULL, source_url TEXT NOT NULL,
 title TEXT NOT NULL, config_json TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'draft',
 pause_reason TEXT, generation_campaign_id TEXT REFERENCES campaigns(id),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE(marketplace,source_url)
);
CREATE TABLE business_settings (
 id INTEGER PRIMARY KEY CHECK(id=1), config_json TEXT NOT NULL
);
INSERT INTO business_settings VALUES(1,'{}');
CREATE TABLE business_accounts (
 id TEXT PRIMARY KEY, platform TEXT NOT NULL CHECK(platform IN('youtube','instagram')),
 label TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'unknown' CHECK(status IN('unknown','eligible','ineligible','revoked')),
 mode TEXT NOT NULL CHECK(mode IN('manual','mock')), country TEXT NOT NULL DEFAULT 'IN',
 evidence TEXT NOT NULL DEFAULT '', credential_ref TEXT, created_at TEXT NOT NULL,
 UNIQUE(platform,label)
);
CREATE TABLE business_assignments (
 clip_id TEXT PRIMARY KEY REFERENCES source_clips(id), opportunity_id TEXT NOT NULL REFERENCES business_opportunities(id),
 sponsorship_group TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE business_deliveries (
 id TEXT PRIMARY KEY, opportunity_id TEXT NOT NULL REFERENCES business_opportunities(id),
 video_id TEXT NOT NULL REFERENCES generated_videos(id), account_id TEXT NOT NULL REFERENCES business_accounts(id),
 status TEXT NOT NULL DEFAULT 'scheduled', due_at REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
 available_at REAL NOT NULL DEFAULT 0, issued_at REAL, published_url TEXT UNIQUE, submission_ref TEXT,
 qualifying_views INTEGER, pool_total_views INTEGER, estimated_amount TEXT,
 approved_amount TEXT, rejection_reason TEXT, terms_hash TEXT NOT NULL, last_error TEXT,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE(opportunity_id,video_id,account_id),
 UNIQUE(video_id,account_id)
);
CREATE INDEX deliveries_due ON business_deliveries(status,due_at,available_at);
CREATE TABLE business_actions (
 id TEXT PRIMARY KEY, delivery_id TEXT REFERENCES business_deliveries(id), opportunity_id TEXT REFERENCES business_opportunities(id),
 kind TEXT NOT NULL, instruction TEXT NOT NULL, target_url TEXT, status TEXT NOT NULL DEFAULT 'open',
 dedupe_key TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE business_ledger (
 id TEXT PRIMARY KEY, opportunity_id TEXT NOT NULL REFERENCES business_opportunities(id),
 delivery_id TEXT REFERENCES business_deliveries(id), kind TEXT NOT NULL CHECK(kind IN('approved','received','fee','processing_cost')),
 amount TEXT NOT NULL, currency TEXT NOT NULL, evidence TEXT NOT NULL, external_ref TEXT NOT NULL UNIQUE,
 simulated INTEGER NOT NULL DEFAULT 0 CHECK(simulated IN(0,1)), created_at TEXT NOT NULL
);
CREATE TABLE business_metrics (
 id TEXT PRIMARY KEY, delivery_id TEXT NOT NULL REFERENCES business_deliveries(id),
 qualifying_views INTEGER NOT NULL, pool_total_views INTEGER, evidence TEXT NOT NULL,
 external_ref TEXT NOT NULL UNIQUE, measured_at REAL NOT NULL
);
CREATE TABLE business_events (
 id TEXT PRIMARY KEY, event TEXT NOT NULL, details_json TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE oauth_sessions (
 state_hash TEXT PRIMARY KEY, platform TEXT NOT NULL, verifier_ref TEXT NOT NULL,
 redirect_uri TEXT NOT NULL, expires_at REAL NOT NULL, consumed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE business_reviews (
 video_id TEXT NOT NULL REFERENCES generated_videos(id), opportunity_id TEXT NOT NULL REFERENCES business_opportunities(id),
 terms_hash TEXT NOT NULL, evidence TEXT NOT NULL, created_at TEXT NOT NULL,
 PRIMARY KEY(video_id,opportunity_id)
);
