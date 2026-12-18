"""Resume only the explicitly approved local job after a normal ClipFlow restart."""
from pathlib import Path
import json,subprocess,os
from backend.process_lock import ProcessLock
ROOT=Path(__file__).resolve().parents[2]
def resume():
    path=ROOT/'data/ai-video/approved-job.json'
    if not path.is_file():return
    state=json.loads(path.read_text())
    if not state.get('approved') or state.get('state') not in ('pending','running','waiting'):return
    try:lock=ProcessLock(ROOT/'.tools/wangp/worker.lock')
    except RuntimeError:return
    lock.close()
    folder=Path(state['output']).resolve()
    if not folder.is_relative_to((ROOT/'media/ai-video').resolve()):raise ValueError('Invalid approved output location')
    with (folder/'worker.log').open('a',encoding='utf8') as out,(folder/'worker-error.log').open('a',encoding='utf8') as err:
        subprocess.Popen([str(ROOT/'.venv/Scripts/python.exe'),str(ROOT/'scripts/wan_background.py')],cwd=ROOT,stdout=out,stderr=err,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
