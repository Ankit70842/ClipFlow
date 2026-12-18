CREATE TABLE publishing_profiles (
 key TEXT PRIMARY KEY, channel_id TEXT NOT NULL REFERENCES niche_channels(id),
 config_json TEXT NOT NULL DEFAULT '{}', public_approved INTEGER NOT NULL DEFAULT 0,
 approval_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE publishing_metrics (
 platform TEXT NOT NULL, connection_id TEXT NOT NULL, external_id TEXT NOT NULL,
 data_json TEXT NOT NULL, captured_at REAL NOT NULL,
 PRIMARY KEY(platform,connection_id,external_id)
);
CREATE TABLE oauth_audience (
 app_ref TEXT PRIMARY KEY, mode TEXT NOT NULL, evidence TEXT NOT NULL, declared_at REAL NOT NULL
);
CREATE TABLE publishing_trends (
 channel_id TEXT NOT NULL REFERENCES niche_channels(id), url TEXT NOT NULL,
 data_json TEXT NOT NULL, observed_at REAL NOT NULL, PRIMARY KEY(channel_id,url)
);
INSERT INTO publishing_profiles(key,channel_id)
 SELECT 'youtube:'||id,'scene-decoded' FROM youtube_connections;
