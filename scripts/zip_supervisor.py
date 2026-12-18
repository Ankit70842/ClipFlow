"""Supervise only the existing Zip preview; Task Scheduler owns process lifetime."""
import sys,os,json,time,subprocess,ctypes
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend.database import Database
from backend.business.service import Business
from backend.notifications import Notifications
from backend.process_lock import ProcessLock
F=ROOT/'media/cinematic/zip-phone';db=Database(ROOT/'data/clipflow.db')
FLAGS=getattr(subprocess,'CREATE_NO_WINDOW',0)

def read(name):
    try:return json.loads((F/name).read_text())
    except (OSError,ValueError):return {}

def write(name,value):
    target=F/name;tmp=target.with_name(target.name+'.supervisor.tmp');tmp.write_text(json.dumps(value,indent=2));tmp.replace(target)

def notice(text):Notifications(Business(db,None),8765).local('ClipFlow Zip needs attention',text)

def processes():
    command="Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.CommandLine -match 'zip_explainer_job.py|story_voice.py' } | Select-Object ProcessId,ParentProcessId,CreationDate,KernelModeTime,UserModeTime,CommandLine | ConvertTo-Json -Compress"
    r=subprocess.run(['powershell.exe','-NoProfile','-Command',command],capture_output=True,text=True,timeout=15,creationflags=FLAGS)
    if r.returncode:raise RuntimeError('Cannot verify Windows worker identity: '+r.stderr[-400:])
    data=json.loads(r.stdout or '[]');data=data if isinstance(data,list) else [data]
    return [r for r in data if 'zip_explainer_job.py' in r.get('CommandLine','') or 'zip-phone' in r.get('CommandLine','')]

def fail(reason):
    data=read('job-status.json');data.update(stage='failed',error=reason,updated_at=time.time(),worker_verified=False)
    write('job-status.json',data);write('supervisor-failure.json',data)
    with db.connect() as c:
        c.execute('INSERT INTO studio_runs VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET state_json=excluded.state_json,next_run=excluded.next_run',('authored:zip-phone-20261126',time.time(),json.dumps(data)))
        Business(db,None).action(c,'blocked',reason,'zip-supervision-failed')
    notice(reason)

def main():
    if '--survival-test' in sys.argv:
        # Task Scheduler, rather than the short-lived registering shell, owns us.
        time.sleep(3);write('survival-test.json',{'passed':True,'pid':os.getpid(),'completed_at':time.time(),'scheduler_owned':True});return
    lock=ProcessLock(F/'supervisor.lock')
    try:
        recovery=read('recovery-state.json');attempts=recovery.get('attempts',0)
        previous=None;last_progress=time.monotonic();missing_since=None;launch=None
        while True:
            state=read('job-status.json');rows=processes()
            workers=[r for r in rows if 'zip_explainer_job.py' in r.get('CommandLine','')]
            live=bool(workers)
            heartbeat={'supervisor_pid':os.getpid(),'worker_pids':[r['ProcessId'] for r in workers],'worker_verified':live,'updated_at':time.time(),'recovery_attempts':attempts,'heartbeat_timeout_seconds':120,'stall_timeout_seconds':1800}
            write('heartbeat.json',heartbeat)
            with db.connect() as c:
                current=c.execute('SELECT state_json FROM studio_runs WHERE key=?',('authored:zip-phone-20261126',)).fetchone()
                data=json.loads(current[0]) if current else state
                data.update(heartbeat);c.execute('INSERT INTO studio_runs VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET next_run=excluded.next_run,state_json=excluded.state_json',('authored:zip-phone-20261126',time.time()+120,json.dumps(data)))
            if state.get('stage')=='completed':
                path=Path(state.get('output',''));qc=read('quality.json')
                from backend.generation.media import probe
                if not path.is_file() or not qc.get('decoded_full_output') or not qc.get('passed'):fail('Completion marker lacks a validated MP4');return
                m=probe(path)
                if not m['audio'] or m['width']!=1080 or m['height']!=1920:fail('Final MP4 playback metadata failed');return
                write('supervisor-completed.json',{'output':str(path),'validated':True,'updated_at':time.time()});return
            if state.get('stage')=='failed' and not live:
                fail('Zip worker reported failure: '+state.get('error','See failure.json'));return
            # Include narration descendants: a waiting launcher is not proof of progress.
            narrator_cpu=sum(int(r.get('KernelModeTime',0))+int(r.get('UserModeTime',0)) for r in rows if 'story_voice.py' in r.get('CommandLine','')) if state.get('stage')=='narration' else 0
            signature=(narrator_cpu,max((p.stat().st_mtime_ns for p in F.glob('voice-beat-*.wav')),default=0),state.get('updated_at'))
            if signature!=previous:last_progress=time.monotonic();previous=signature
            if live:
                missing_since=None
                # Safety holds are intentionally idle. Their existing six-hour limit applies.
                if state.get('stage')=='waiting_for_safe_resources':last_progress=time.monotonic()
                if time.monotonic()-last_progress>1800:
                    # Identity checked above; terminate only this Zip tree, never unrelated Python.
                    ids={r['ProcessId'] for r in workers};roots=[r['ProcessId'] for r in workers if r['ParentProcessId'] not in ids]
                    for pid in roots:subprocess.run(['taskkill.exe','/PID',str(pid),'/T','/F'],capture_output=True,timeout=15,creationflags=FLAGS)
                    write('unexpected-exit.json',{'reason':'No CPU/checkpoint/status progress for 1800 seconds','time':time.time()})
                    last_progress=time.monotonic()
            else:
                if missing_since is None:missing_since=time.monotonic()
                if time.monotonic()-missing_since>=120:
                    if attempts>=1:fail('Zip worker disappeared again; bounded recovery exhausted. Checkpoints retained.');return
                    attempts+=1;write('recovery-state.json',{'attempts':attempts,'reason':'Verified worker absent for 120 seconds','time':time.time()})
                    notice('Zip worker exited unexpectedly. Resuming saved assets once; no video is complete yet.')
                    with (F/'worker-recovery.log').open('ab') as log:
                        launch=subprocess.Popen([str(ROOT/'.venv/Scripts/python.exe'),'-u',str(ROOT/'scripts/zip_explainer_job.py')],cwd=ROOT,stdout=log,stderr=log,creationflags=FLAGS)
                    missing_since=None;last_progress=time.monotonic()
            time.sleep(30)
    except Exception as error:fail('Zip supervisor stopped: '+str(error))
    finally:lock.close()

if __name__=='__main__':main()
