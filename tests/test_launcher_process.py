"""Real Windows process, HTTP, crash recovery and clean shutdown."""
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import httpx
from types import SimpleNamespace
import launcher

ROOT=Path(__file__).resolve().parents[1]


def wait_for(predicate, timeout=15):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        try:
            value=predicate()
            if value:
                return value
        except (httpx.HTTPError,KeyError):
            pass
        time.sleep(.1)
    raise AssertionError('Local process did not reach expected state')


def test_launcher_crash_restart_duplicate_and_clean_shutdown(tmp_path,monkeypatch):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    database=tmp_path/'process.db'
    command=[sys.executable,str(ROOT/'launcher.py'),'--no-browser','--port',str(port),'--database',str(database)]
    processes=[]
    def launch():
        process=subprocess.Popen(command,cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        processes.append(process)
        return process
    client=httpx.Client(base_url=f'http://127.0.0.1:{port}',timeout=2,trust_env=False,headers={'X-ClipFlow-Request':'1'})
    try:
        first=launch()
        wait_for(lambda:client.get('/api/health').status_code==200)
        opened=[]
        monkeypatch.setattr(launcher.webbrowser,'open',lambda url: opened.append(url))
        launcher.open_when_ready(SimpleNamespace(should_exit=False),port)
        assert opened==[f'http://127.0.0.1:{port}']
        duplicate=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=10)
        assert duplicate.returncode==1
        assert 'in use' in duplicate.stderr
        assert client.post('/api/automation/start').status_code==200
        job=client.post('/api/jobs',json={'kind':'demo_success','duration':3,'retry_delay':0,'max_retries':1,'idempotency_key':'crash-recovery'}).json()
        wait_for(lambda:client.get('/api/jobs/'+job['id']).json()['status']=='running')
        client.post('/api/automation/pause').raise_for_status()
        first.kill()  # Deliberately simulate abrupt termination, not an orderly shutdown.
        first.wait(timeout=5)
        second=launch()
        wait_for(lambda:client.get('/api/health').status_code==200)
        assert client.get('/api/overview').json()['automation']['state']=='paused'
        recovered=client.get('/api/jobs/'+job['id']).json()
        assert recovered['status']=='retry_scheduled'
        assert recovered['attempts']==1
        client.post('/api/automation/resume').raise_for_status()
        wait_for(lambda:client.get('/api/jobs/'+job['id']).json()['status']=='completed')
        client.post('/api/automation/emergency_stop').raise_for_status()
        os.kill(second.pid,signal.CTRL_BREAK_EVENT)
        assert second.wait(timeout=10)==0
        third=launch()
        wait_for(lambda:client.get('/api/health').status_code==200)
        assert client.get('/api/overview').json()['automation']['state']=='emergency_stopped'
        os.kill(third.pid,signal.CTRL_BREAK_EVENT)
        assert third.wait(timeout=10)==0
    finally:
        client.close()
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
