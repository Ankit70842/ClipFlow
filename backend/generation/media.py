import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

CREATE_FLAGS=getattr(subprocess,'CREATE_NO_WINDOW',0)


class MediaError(Exception):
    pass


class Interrupted(MediaError):
    pass


def ffmpeg():
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def run(args,cwd,guard=lambda:None,timeout=600):
    """No shell or untrusted command fragments. File output prevents pipe deadlocks."""
    log=Path(cwd)/'command.log'
    guard()
    with log.open('w+b') as stream:
        proc=subprocess.Popen([ffmpeg(),'-hide_banner','-nostdin','-y',*map(str,args)],cwd=cwd,stdout=stream,stderr=stream,creationflags=CREATE_FLAGS)
        start=time.monotonic()
        try:
            while proc.poll() is None:
                guard()
                if time.monotonic()-start>timeout:
                    raise MediaError('Media operation timed out')
                time.sleep(.15)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)
    output=log.read_text(errors='replace')
    if proc.returncode:
        raise MediaError('FFmpeg failed: '+output[-1600:])
    return output


def probe(path):
    import av
    try:
        with av.open(str(path)) as container:
            video=next(iter(container.streams.video),None)
            audio=next(iter(container.streams.audio),None)
            duration=float(container.duration or 0)/av.time_base
            if not duration and video and video.duration:
                duration=float(video.duration*video.time_base)
            return {'duration':duration,'width':video.width if video else 0,'height':video.height if video else 0,
                    'audio':bool(audio),'fps':float(video.average_rate or 30) if video else 0}
    except Exception:
        raise MediaError('Unreadable or incomplete source media') from None


def digest(path,guard=lambda:None):
    value=hashlib.sha256()
    with Path(path).open('rb') as stream:
        while data:=stream.read(1024**2):
            guard();value.update(data)
    return value.hexdigest()


def extract_audio(source,output,start,duration,guard):
    run(['-ss',start,'-i',source,'-t',duration,'-vn','-ac',1,'-ar',16000,'-c:a','pcm_s16le',output],output.parent,guard)


def audio_events(path):
    import wave,numpy as np
    with wave.open(str(path),'rb') as stream:
        rate=stream.getframerate()
        data=np.frombuffer(stream.readframes(stream.getnframes()),dtype=np.int16).astype(np.float32)/32768
    energies=[float(np.sqrt(np.mean(data[i:i+rate]**2))) for i in range(0,len(data),rate) if len(data[i:i+rate])]
    if not energies:
        return []
    baseline=float(np.median(energies))+.002
    return [(i,min(3,value/baseline)) for i,value in enumerate(energies)]


def scene_events(source,duration,folder,guard):
    log=run(['-i',source,'-t',duration,'-vf',"scale=320:-2,select='gt(scene,0.28)',showinfo",'-an','-f','null','-'],folder,guard)
    return [float(v) for v in re.findall(r'pts_time:([\d.]+)',log)]


def choose_highlight(duration,campaign,energies,scenes,segments):
    length=min(campaign.max_duration,duration)
    if duration<campaign.min_duration:
        raise MediaError('Source is shorter than the campaign minimum')
    if duration<=60 and duration<=campaign.max_duration:
        return 0,duration,{'strategy':'existing short clip; analysis skipped'}
    words=('wow','unbelievable','wait','what','amazing','no way','incredible','finally','perfect','surprise','win')
    candidates=range(0,max(1,int(duration-length)+1),2)
    def score(start):
        end=start+length
        audio=sum(max(0,v-1) for t,v in energies if start<=t<end)
        reactions=sum(max(0,v-1.8)*2 for t,v in energies if start<=t<end)
        cuts=min(8,sum(start<=t<end for t in scenes))*.5
        transcript=sum(sum(w in s['text'].lower() for w in words) for s in segments if start<=s['start']<end)
        return audio+reactions+cuts+transcript*2
    start=max(candidates,key=score)
    return float(start),length,{'strategy':'audio peaks + reaction intensity + scene changes + transcript cues','score':round(score(start),2),'scene_changes':len(scenes)}
