"""Resume the same isolated end-to-end fixture after a verified implementation fix."""
import json
import time
import sys
from backend.database import Database
from backend.workers.queue import Queue
from backend.generation.pipeline import Pipeline
from backend.generation.campaigns import ROOT
from backend.generation.media import probe

db=Database(ROOT/'data/generation-demo.db');db.migrate()
q=Queue(db)
if '--refresh-draft' in sys.argv:
    with db.connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        ids=[r[0] for r in conn.execute("SELECT video_id FROM video_artifacts WHERE campaign_id='demo-campaign'")]
        for video_id in ids:
            conn.execute('DELETE FROM video_artifacts WHERE video_id=?',(video_id,))
            conn.execute('DELETE FROM generated_videos WHERE id=?',(video_id,))
        conn.execute("UPDATE candidate_tasks SET status='queued' WHERE id IN(SELECT candidate_id FROM render_jobs WHERE campaign_id='demo-campaign')")
        conn.execute("UPDATE automation_settings SET state='running'")
        conn.commit()
q.recover()
with db.connect() as conn:
    row=conn.execute('SELECT j.id FROM processing_jobs j JOIN render_jobs r ON r.job_id=j.id ORDER BY j.created_at DESC LIMIT 1').fetchone()
    conn.execute("UPDATE processing_jobs SET status='pending',available_at=0,attempts=0 WHERE id=?",(row[0],))
job=q.claim()
if not job:
    raise RuntimeError('Resume requires the isolated test automation to be running')
started=time.monotonic()
result=Pipeline(db,q).run(job)
q.finish(job)
result.update(test_wall_seconds=round(time.monotonic()-started,2),database=str(db.path),output_probe=probe(result['path']))
q.control('emergency_stop')
(ROOT/'docs/generation-result.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps(result,indent=2))
