"""Offline cinematic preset: neural voice, authored 3D animation, score and QC.

No network or Codex at runtime. Expensive frames survive interruptions, while
guards stop Blender immediately during gaming, emergency stop or shutdown.
"""
from pathlib import Path
import json
import time
import subprocess
import re
import difflib
import shutil
from backend.generation.media import run,probe,MediaError,CREATE_FLAGS,digest
from backend.generation import ai
from backend.generation.captions import clean,stamp
from backend.studio.neural_voice import speak_story
from backend.studio.soundtrack import compose

ROOT=Path(__file__).resolve().parents[2]
STORY=Path(__file__).with_name('cinematic_story.json')

def example():
    s=json.loads(STORY.read_text(encoding='utf8'))
    return {'channel_id':'scene-decoded','topic':s['title'],'format':'short','content_type':'fiction',
        'visual':'cinematic_keeper','sources':[],'facts':[],'script':' '.join(x['text'] for x in s['shots']),
        'research_evidence':'Authored fictional keeper story, original procedural character and sets; no factual claims or third-party footage.',
        'use_local_ai':False,'generated_music':True,'disclosure':s['disclosure']}

def blender(config,guard):
    executables=sorted((ROOT/'.tools').glob('blender-*/blender.exe'))
    if not executables:raise MediaError('Portable Blender is missing; cinematic generation cannot fall back to slides')
    folder=Path(config['folder']);file=folder/('blender-config-'+config['mode']+'.json');file.write_text(json.dumps(config),encoding='utf8')
    with (folder/'blender.log').open('w',encoding='utf8') as log:
        guard();proc=subprocess.Popen([str(executables[-1]),'-b','-t','4','--python',str(Path(__file__).with_name('blender_story.py')),'--',str(file)],cwd=ROOT,stdout=log,stderr=log,creationflags=CREATE_FLAGS)
        started=time.monotonic()
        try:
            while proc.poll() is None:
                guard()
                if time.monotonic()-started>3500:raise MediaError('Cinematic renderer time limit reached; completed frames retained')
                time.sleep(.35)
        finally:
            if proc.poll() is None:proc.kill();proc.wait(timeout=15)
    if proc.returncode:raise MediaError('Blender failed; inspect the local render log')
    if not (folder/('blender-'+config['mode']+'.json')).exists():raise MediaError('Blender did not finish the requested stage')

def captions(segments,path,duration):
    header='''[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,Arial,58,&H00FFFFFF,&H008BC7F6,&H00201610,&H70000000,-1,0,0,0,100,100,0,0,1,3,1,2,100,100,380,1
Style: Credit,Arial,25,&H00C9D5DE,&H00C9D5DE,&H00201610,&H70000000,0,0,0,0,100,100,1,0,1,1,0,8,80,80,130,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
'''
    cues=[]
    for seg in segments:
        words=seg.get('words',[])
        for i in range(0,len(words),4):
            group=words[i:i+4];start=group[0]['start'];end=min(duration,group[-1]['end']+.07)
            if end<=start:continue
            text=' '.join(clean(w['word']) for w in group)
            cues.append({'start':start,'end':end,'text':text})
    for i,c in enumerate(cues):
        if i+1<len(cues):c['end']=min(c['end'],cues[i+1]['start'])
        header+=f'Dialogue: 0,{stamp(c["start"])},{stamp(c["end"])},Caption,,0,0,0,,{{\\fad(70,90)\\fscx96\\fscy96\\t(0,100,\\fscx100\\fscy100)}}{c["text"]}\n'
    header+=f'Dialogue: 1,0:00:00.00,{stamp(duration)},Credit,,0,0,0,,SCENE DECODED  |  ORIGINAL FICTION\n'
    path.write_text(header,encoding='utf8');return cues

def generate(spec,folder,guard):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True);start=time.monotonic()
    expected=example()
    if spec.script!=expected['script'] or spec.topic!=expected['topic'] or spec.format!='short':
        raise MediaError('This authored cinematic preset requires its matching fictional script; arbitrary narration needs a newly storyboarded scene set')
    story=json.loads(STORY.read_text(encoding='utf8'))
    # Cache identity includes scene code and voice code so edits cannot reuse stale frames.
    import hashlib
    key=hashlib.sha256(STORY.read_bytes()+Path(__file__).with_name('blender_story.py').read_bytes()+Path(__file__).with_name('neural_voice.py').read_bytes()).hexdigest()[:20]
    cache=ROOT/'media/cinematic'/key;cache.mkdir(parents=True,exist_ok=True)
    if not (cache/'narration.wav').exists():speak_story(story,cache,guard)
    timing=json.loads((cache/'story-timing.json').read_text());duration=timing['duration']
    if not 30<=duration<=60:raise MediaError('Cinematic story must be 30–60 seconds')
    shutil.copyfile(cache/'narration.wav',folder/'narration.wav');shutil.copyfile(cache/'story-timing.json',folder/'story-timing.json')
    run(['-i',folder/'narration.wav','-ac','1','-ar','16000',folder/'asr.wav'],folder,guard)
    segments=ai.transcribe(folder/'asr.wav','en',guard);confidence=ai.caption_confidence(segments)
    norm=lambda s:re.sub(r'[^a-z]','',s.lower())
    match=difflib.SequenceMatcher(None,norm(spec.script),norm(' '.join(s['text'] for s in segments))).ratio()
    if match<.92:raise MediaError('Cinematic narration/caption mismatch requires review')
    cues=captions(segments,folder/'captions.ass',duration)
    compose(timing,folder/'original-score-foley.wav',guard)
    if not (cache/'blender-render.json').exists():blender({'folder':str(cache),'mode':'render','width':1080,'height':1920,'samples':48},guard)
    args=['-framerate','24','-i',cache/'frames/frame-%04d.png','-i',folder/'narration.wav','-i',folder/'original-score-foley.wav',
        '-filter_complex_threads','2','-filter_complex','[0:v]ass=filename=captions.ass,format=yuv420p[v];[1:a]volume=1.3[n];[n][2:a]amix=inputs=2:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=9[a]',
        '-map','[v]','-map','[a]','-t',duration,'-c:a','aac','-b:a','192k','-movflags','+faststart','-map_metadata','-1']
    output=folder/'video.mp4'
    try:
        run(args+['-c:v','h264_nvenc','-preset','p6','-rc','vbr','-cq','18','-b:v','10M',output],folder,guard);encoder='h264_nvenc'
    except MediaError:
        guard();run(args+['-c:v','libx264','-preset','medium','-crf','18','-threads','4',output],folder,guard);encoder='libx264'
    info=probe(output);log=run(['-i',output,'-vf','blackdetect=d=.4:pix_th=.06','-af','volumedetect','-f','null','-'],folder,guard)
    black=sum(map(float,re.findall(r'black_duration:([\d.]+)',log)));peak=re.findall(r'max_volume: (-?[\d.]+) dB',log)
    errors=[]
    if (info['width'],info['height'])!=(1080,1920):errors.append('dimensions')
    if not info['audio'] or not peak or float(peak[-1])<-45:errors.append('missing_audio')
    if black>.4:errors.append('black_frames')
    if abs(info['duration']-duration)>.15:errors.append('duration')
    if not cues or any(c['end']<=c['start'] or c['end']>duration for c in cues):errors.append('captions')
    qc={'passed':not errors,'errors':errors,'media':info,'decoded_full_output':True,'black_seconds':black,'caption_confidence':confidence,
        'narration_match':round(match,4),'subtitle_cues':len(cues),'editorial_review_required':True,'encoder':encoder,
        'processing_seconds':round(time.monotonic()-start,2),'visual_engine':'Blender 4.5 Eevee, native 1080x1920, 48 samples, 24fps',
        'shots':len(timing['shots']),'voice':'Kokoro-82M int8 bm_george, no cloned identity','rights':'Authored fictional story, procedural 3D, synthesized score and foley; no external footage',
        'creative_quality':'Requires human approval; technical QC does not certify creative quality or viewer retention'}
    if errors:raise MediaError('Cinematic QC rejected: '+','.join(errors))
    metadata={'title':story['title'],'hook':story['shots'][0]['text'],'script':spec.script,'commentary':spec.script,
        'description':story['description']+'\n'+story['disclosure']+'\n#SceneDecoded #OriginalAnimation #ShortFilm',
        'hashtags':['SceneDecoded','OriginalAnimation','ShortFilm'],'disclosure':story['disclosure'],'editorial_review_required':True,
        'ai_model':'Kokoro-82M int8 ONNX; authored original script and Blender animation','content_type':'fiction'}
    run(['-ss','2','-i',output,'-frames:v','1',folder/'thumbnail.jpg'],folder,guard)
    for i in range(3):run(['-ss',duration*(i+.5)/3,'-i',output,'-vf','scale=1080:1350:force_original_aspect_ratio=increase,crop=1080:1350','-frames:v','1',folder/f'carousel-{i+1}.jpg'],folder,guard)
    for name,data in [('quality.json',qc),('metadata.json',metadata),('transcript.json',segments)]:
        (folder/name).write_text(json.dumps(data,indent=2),encoding='utf8')
    return metadata,qc
