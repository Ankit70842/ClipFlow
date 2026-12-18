"""Production is explicit and excludes demonstration providers, jobs and campaigns."""
def enabled(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='production_settings'").fetchone(): return False
    return bool(conn.execute('SELECT enabled FROM production_settings WHERE id=1').fetchone()[0])


def initialize(db):
    with db.connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('UPDATE production_settings SET enabled=1')
        conn.execute("UPDATE discovery_providers SET enabled=0,mode='disabled in production' WHERE id='synthetic'")
        conn.execute("UPDATE processing_jobs SET status='cancelled' WHERE provider_id='synthetic' AND status IN('pending','running','retry_scheduled')")
        conn.execute("UPDATE processing_jobs SET status='cancelled' WHERE operation='demo' AND id NOT IN(SELECT job_id FROM render_jobs) AND id NOT IN(SELECT job_id FROM original_jobs) AND status IN('pending','running','retry_scheduled')")
        conn.execute("UPDATE candidate_tasks SET status='cancelled',reason='Synthetic data excluded from production' WHERE lane='synthetic'")
        conn.execute("UPDATE business_opportunities SET state='paused',pause_reason='Simulation excluded from production' WHERE json_extract(config_json,'$.simulation')=1")
        conn.execute("UPDATE campaigns SET active=0 WHERE id IN(SELECT generation_campaign_id FROM business_opportunities WHERE json_extract(config_json,'$.simulation')=1)")
        conn.commit()
