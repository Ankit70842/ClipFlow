"""One durable, idle-only deployment; never interrupts existing processing or provider writes.

Runs detached. Normal ClipFlow owns recurring learning after activation. No accounts or media work.
"""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import json,socket,subprocess,time,traceback
from backend.database import Database
from backend.process_lock import ProcessLock
from backend.workers.queue import timestamp
from backend.business.service import Business
from backend.notifications import Notifications

def main(job_id):
    db=Database(ROOT/'data/clipflow.db');db.migrate()
    lock=ProcessLock(ROOT/'data/learning-activation.lock');key='learning-activation:'+job_id
    def save(data,next_run=0):
        with db.connect() as c:c.execute('INSERT INTO studio_runs VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET state_json=excluded.state_json,next_run=excluded.next_run',(key,next_run,json.dumps(data)))
    def restore():
        with db.connect() as c:
            row=c.execute('SELECT state_json FROM studio_runs WHERE key=?',(key,)).fetchone()
            if row:
                data=json.loads(row[0]);marker=data.get('pause_marker')
                if marker:c.execute("UPDATE automation_settings SET state=?,updated_at=? WHERE state='paused' AND updated_at=?",(data['previous_state'],timestamp(),marker))
    try:
        with db.connect() as c:previous=c.execute('SELECT state_json FROM studio_runs WHERE key=?',(key,)).fetchone()
        if previous and json.loads(previous[0]).get('status')=='completed':return
        restore();save({'status':'waiting_for_idle','job_id':job_id})
        # Only the independent local helper waits. Codex never waits for this deployment.
        while True:
            with db.connect() as c:
                c.execute('BEGIN IMMEDIATE')
                busy=c.execute("SELECT 1 FROM processing_jobs WHERE status='running' LIMIT 1").fetchone()
                writing=c.execute("SELECT 1 FROM social_outbox WHERE status IN ('sending','processing') LIMIT 1").fetchone()
                uploading=c.execute("SELECT 1 FROM youtube_uploads WHERE status IN ('initiating','uploading','resuming') LIMIT 1").fetchone()
                if busy or writing or uploading:c.rollback()
                else:
                    row=c.execute('SELECT state FROM automation_settings WHERE id=1').fetchone();marker=timestamp()
                    data={'status':'activating','job_id':job_id,'previous_state':row[0],'pause_marker':marker}
                    c.execute("UPDATE automation_settings SET state='paused',updated_at=? WHERE id=1 AND state!='emergency_stopped'",(marker,))
                    c.execute('UPDATE studio_runs SET state_json=? WHERE key=?',(json.dumps(data),key));c.commit();break
            time.sleep(60)
        def background(action):
            result=subprocess.run(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(ROOT/'scripts/background.ps1'),'-Action',action],cwd=ROOT,capture_output=True,timeout=20,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if result.returncode:raise RuntimeError('Local service '+action+' failed')
        background('Stop')
        # Release detection only, bounded to 15 seconds; no rendering/job progress queries.
        for _ in range(30):
            try:
                with socket.create_connection(('127.0.0.1',8765),timeout=.3):pass
            except OSError:break
            time.sleep(.5)
        else:raise TimeoutError('Server shutdown did not complete safely')
        # The previous supervisor must release its exclusive file before its replacement starts.
        for _ in range(20):
            try:
                with (ROOT/'data/background-watchdog.lock').open('a+b'):pass
                break
            except PermissionError:time.sleep(.25)
        else:raise TimeoutError('Previous supervisor has not released its lock')
        background('Start')
        import urllib.request
        for _ in range(30):
            try:
                with urllib.request.urlopen('http://127.0.0.1:8765/api/studio/learning',timeout=1) as response:
                    json.load(response)
                break
            except (OSError,ValueError):time.sleep(.5)
        else:raise TimeoutError('Updated learning endpoint did not become ready')
        restore()
        from backend.workers.queue import Queue
        from backend.studio.service import Studio
        studio=Studio(db,Queue(db),Business(db,None));studio.learning.tick()
        save({'status':'completed','job_id':job_id,'activated_at':time.time(),'public_enabled':studio.governor.policy().public_enabled})
        Notifications(Business(db,None),8765).local('ClipFlow learning ready','Persistent feedback, evaluation and bounded strategy learning are active. Public publishing remains locked.')
        print('Learning activated; no media generated.',flush=True)
    except Exception:
        restore();save({'status':'failed','job_id':job_id,'details':'See data/learning-activation-error.log; existing media and credentials preserved'})
        traceback.print_exc()
        Notifications(Business(db,None),8765).local('ClipFlow learning needs attention','Activation failed safely. See data/learning-activation-error.log. No media was generated.')
        raise
    finally:lock.close()

if __name__=='__main__':main(sys.argv[1])
