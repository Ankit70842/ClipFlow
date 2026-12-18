"""Guarded local tools; no shell, network or interactive dependencies at runtime."""
from pathlib import Path
import subprocess,time,os
from backend.generation.media import CREATE_FLAGS,MediaError

def execute(command,folder,guard,log_name,timeout=1800,env=None):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True);guard();start=time.monotonic()
    with (folder/log_name).open('w',encoding='utf8') as log:
        process=subprocess.Popen(list(map(str,command)),stdout=log,stderr=log,cwd=Path(__file__).resolve().parents[2],creationflags=CREATE_FLAGS,env=env)
        try:
            while process.poll() is None:
                guard()
                if time.monotonic()-start>timeout:raise MediaError('Local tool exceeded its processing budget')
                time.sleep(.3)
        finally:
            if process.poll() is None:process.kill();process.wait(timeout=15)
    if process.returncode:raise MediaError('Local tool failed: '+(folder/log_name).read_text(errors='replace')[-1800:])
    return round(time.monotonic()-start,3)
