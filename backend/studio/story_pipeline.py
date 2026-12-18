"""General story pipeline: plan -> generated sets -> reusable motion -> movie."""
from pathlib import Path
import json,hashlib,time,shutil,os,difflib,re
from backend.studio.story_engine import StoryPlan
from backend.studio.local_process import execute
from backend.studio.visual_model import assets
from backend.generation import ai
from backend.generation.media import run,probe,MediaError,digest
from backend.generation.captions import stamp,clean

ROOT=Path(__file__).resolve().parents[2]

def script_similarity(expected,spoken):
    normalize=lambda t:re.sub('[^a-z0-9]','',t.lower())
    # Auto-junk discards frequently repeated letters in a paragraph and can
    # turn one proper-name spelling difference into a false large mismatch.
    return difflib.SequenceMatcher(None,normalize(expected),normalize(spoken),autojunk=False).ratio()

def align_caption_script(segments,script):
    """Align reviewed narration spelling to ASR timing, after an independent match.

Raw recognition is retained separately. This is script-based caption alignment,
not a claim that Whisper recognized every corrected word without uncertainty.
"""
    words=[w for s in segments for w in s['words'] if w['end']>w['start']]
    expected=script.split();heard=' '.join(w['word'] for w in words)
    if not words or script_similarity(script,heard)<.92:raise MediaError('Script alignment requires independently matching speech')
    norm=lambda w:re.sub('[^a-z0-9]','',w.lower())
    matcher=difflib.SequenceMatcher(None,[norm(w['word']) for w in words],[norm(w) for w in expected],autojunk=False)
    aligned=[];changes=[]
    for tag,a,b,c,d in matcher.get_opcodes():
        if tag=='equal':
            aligned.extend(dict(w,word=text) for w,text in zip(words[a:b],expected[c:d]));continue
        if max(b-a,d-c)>8:raise MediaError('Subtitle alignment uncertain; a long missing phrase needs review')
        changes.append({'heard':' '.join(w['word'] for w in words[a:b]),'caption':' '.join(expected[c:d]),'timing_estimated':tag!='replace' or b-a!=d-c})
        if c==d:continue
        start=words[a]['start'] if a<b else (words[a-1]['end'] if a else 0)
        end=words[b-1]['end'] if a<b else (words[a]['start'] if a<len(words) else words[-1]['end'])
        if end-start<.025:raise MediaError('Subtitle alignment has no reliable timing gap; review the narration')
        weights=[max(1,len(norm(t))) for t in expected[c:d]];total=sum(weights);cursor=start
        for text,weight in zip(expected[c:d],weights):
            finish=cursor+(end-start)*weight/total
            aligned.append({'word':text,'start':cursor,'end':finish,'script_aligned':True});cursor=finish
    return [{'start':aligned[0]['start'],'end':aligned[-1]['end'],'text':script,'words':aligned}],changes

def cache_key(plan):
    h=hashlib.sha256(plan.model_dump_json().encode())
    for name in ['scene_renderer.py','story_audio.py','motion_timing.py']:h.update(Path(__file__).with_name(name).read_bytes())
    return h.hexdigest()[:20]

def prepare(plan,guard=lambda:None):
    cache=ROOT/'media/cinematic'/('story-'+cache_key(plan));cache.mkdir(parents=True,exist_ok=True)
    (cache/'story-plan.json').write_text(plan.model_dump_json(indent=2),encoding='utf8')
    # Audio is independent of graphics code; cache it across visual refinements.
    voice_key=hashlib.sha256((plan.model_dump_json()+str((ROOT/'scripts/story_voice.py').stat().st_mtime_ns)).encode()).hexdigest()[:20]
    voice=ROOT/'media/cinematic/voices'/voice_key;voice.mkdir(parents=True,exist_ok=True)
    (voice/'story-plan.json').write_text(plan.model_dump_json(indent=2),encoding='utf8')
    if not (voice/'story-timing.json').exists() or not (voice/'narration.wav').exists():
        if plan.voice_engine=='chatterbox_turbo':
            env=os.environ.copy();env['HF_HOME']=str(ROOT/'.cache/huggingface-turbo');env['HF_HUB_OFFLINE']='1'
            execute([ROOT/'.tools/chatterbox/Scripts/python.exe','-u',ROOT/'scripts/story_voice.py',voice],voice,guard,'voice.log',timeout=1200,env=env)
        else:
            from backend.studio.neural_voice import speak_story
            story=plan.model_dump();story['voice']='bf_emma';speak_story(story,voice,guard)
    for name in ['narration.wav','story-timing.json']:shutil.copyfile(voice/name,cache/name)
    return cache

def render(plan,cache,guard,mode='render'):
    config={'folder':str(cache),'mode':mode,'width':1080 if mode=='render' else 540,'height':1920 if mode=='render' else 960,'samples':96 if mode=='render' else 32}
    file=cache/f'{mode}-config.json';file.write_text(json.dumps(config),encoding='utf8')
    executable=sorted((ROOT/'.tools').glob('blender-*/blender.exe'))[-1]
    execute([executable,'-b','-t','4','--disable-autoexec','--python',Path(__file__).with_name('scene_renderer.py'),'--',file],cache,guard,'blender.log',timeout=14000)
    if not (cache/f'scene-{mode}.json').exists():raise MediaError('Scene renderer did not complete')

def captions(segments,path,duration,script=None,font_size=None):
    if script:
        segments,changes=align_caption_script(segments,script)
        path.with_name('caption-alignment.json').write_text(json.dumps({'basis':'Reviewed script aligned to independently checked Whisper word timings','changes':changes,'human_review_required':True},indent=2),encoding='utf8')
    header='''[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Words,Segoe UI,76,&H00FFFFFF,&H0058D8FF,&H001C1510,&H80000000,-1,0,0,0,100,100,0,0,1,4,2,2,90,90,390,1
Style: Brand,Segoe UI,34,&H00EAE4DA,&H00EAE4DA,&H00201610,&H80000000,-1,0,0,0,100,100,2,0,1,1,1,8,80,80,100,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
'''
    words=[w for s in segments for w in s['words'] if w['end']>w['start']];cues=[]
    for i in range(0,len(words),3):
        group=words[i:i+3];start=group[0]['start'];end=min(duration,group[-1]['end']+.04,words[i+3]['start'] if i+3<len(words) else duration)
        if end<=start:continue
        text=' '.join(clean(w['word']) for w in group)
        if len(text)>28:text=text.rsplit(' ',1)[0]+'\\N'+text.rsplit(' ',1)[1]
        header+=f'Dialogue: 0,{stamp(start)},{stamp(end)},Words,,0,0,0,,{{\\fad(50,65)\\fscx94\\fscy94\\t(0,90,\\fscx100\\fscy100)}}{text}\n'
        cues.append({'start':start,'end':end,'text':text})
    header+=f'Dialogue: 1,0:00:00.00,{stamp(duration)},Brand,,0,0,0,,CURIOSITY RENDERED\n'
    if font_size is not None:header=header.replace('Style: Words,Segoe UI,76,','Style: Words,Segoe UI,'+str(font_size)+',')
    path.write_text(header,encoding='utf8');return cues

def generate(spec,folder,guard,preferences=None):
    start=time.monotonic();folder=Path(folder);folder.mkdir(parents=True,exist_ok=True);plan=StoryPlan.model_validate(spec.story_plan);cache=prepare(plan,guard)
    timing=json.loads((cache/'story-timing.json').read_text());duration=timing['duration']
    if not 30<=duration<=60:raise MediaError('Story narration must fit 30–60 seconds; revise beat lengths')
    for name in ['narration.wav','story-timing.json','story-plan.json']:shutil.copyfile(cache/name,folder/name)
    run(['-i',folder/'narration.wav','-ac','1','-ar','16000',folder/'asr.wav'],folder,guard)
    segments=ai.transcribe(folder/'asr.wav','en',guard);confidence=ai.caption_confidence(segments)
    (folder/'raw-transcript.json').write_text(json.dumps(segments,indent=2),encoding='utf8')
    match=script_similarity(spec.script,' '.join(s['text'] for s in segments))
    if match<.92:raise MediaError('Voice/script mismatch; uncertain output requires editorial review')
    # Correct only declared fictional cast-name spellings after the independent
    # speech check passes. Raw ASR spellings/probabilities remain in the record.
    normalize=lambda t:re.sub('[^a-z]','',t.lower())
    names={normalize(c.name) for c in plan.characters.values()}
    expected_names=[w.strip('.,!?') for w in spec.script.split() if normalize(w) in names or normalize(w)[:-1] in names]
    corrections=[];name_index=0
    for segment in segments:
        for word in segment['words']:
            if name_index<len(expected_names) and difflib.SequenceMatcher(None,normalize(word['word']),normalize(expected_names[name_index]),autojunk=False).ratio()>=.78:
                canonical=expected_names[name_index];name_index+=1
                if word['word']!=canonical:
                    corrections.append({'heard':word['word'],'caption':canonical,'basis':'Declared fictional cast and narration script'})
                    word['asr_word']=word['word'];word['word']=canonical
    cues=captions(segments,folder/'captions.ass',duration,script=spec.script,font_size=preferences['settings']['caption_size'] if preferences else None)
    visuals=assets(plan,cache,guard);shutil.copyfile(cache/'visual-assets.json',folder/'visual-assets.json')
    if not (cache/'scene-render.json').exists():render(plan,cache,guard)
    from backend.studio.story_audio import compose
    compose(timing,folder/'score-foley.wav',guard)
    args=['-framerate','24','-i',cache/'frames/frame-%04d.png','-i',folder/'narration.wav','-i',folder/'score-foley.wav','-filter_complex_threads','2','-filter_complex',
        '[0:v]ass=filename=captions.ass,format=yuv420p[v];[1:a]volume=1.2[n];[n][2:a]amix=inputs=2:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=8[a]',
        '-map','[v]','-map','[a]','-t',duration,'-c:a','aac','-b:a','192k','-map_metadata','-1','-movflags','+faststart']
    output=folder/'video.mp4'
    try:run(args+['-c:v','h264_nvenc','-preset','p6','-rc','vbr','-cq','17','-b:v','12M',output],folder,guard);encoder='h264_nvenc'
    except MediaError:
        guard();run(args+['-c:v','libx264','-crf','18','-preset','medium','-threads','4',output],folder,guard);encoder='libx264'
    info=probe(output);log=run(['-i',output,'-vf','blackdetect=d=.4:pix_th=.06','-af','volumedetect','-f','null','-'],folder,guard)
    peak=re.findall(r'max_volume: (-?[\d.]+) dB',log);black=sum(map(float,re.findall(r'black_duration:([\d.]+)',log)));errors=[]
    if (info['width'],info['height'])!=(1080,1920):errors.append('dimensions')
    if abs(info['duration']-duration)>.15:errors.append('duration')
    if not info['audio'] or not peak or float(peak[-1])<-45:errors.append('audio')
    if black>.4:errors.append('black_frames')
    if not cues or any(a['end']>b['start'] for a,b in zip(cues,cues[1:])):errors.append('subtitles')
    qc={'passed':not errors,'errors':errors,'media':info,'decoded_full_output':True,'black_seconds':black,'caption_confidence':confidence,'narration_match':round(match,4),
        'subtitle_cues':len(cues),'encoder':encoder,'processing_seconds':round(time.monotonic()-start,2),'shots':len(plan.shots),'editorial_review_required':True,'caption_name_corrections':corrections,
        'visual_engine':'Blender Eevee ray tracing, licensed professional character, generated DreamShaper matte environments','story_engine':'Validated event graph with reusable rig/motion and object ownership transitions',
        'visual_generation':'Real local text-to-image model, not text-to-video; character and prop motion is rig-driven 3D','creative_quality':'Human review required; no claim that technical checks establish artistic quality or retention'}
    if errors:raise MediaError('Story QC failed: '+','.join(errors))
    metadata={'title':plan.title,'hook':plan.shots[0].text,'script':spec.script,'commentary':spec.script,'description':plan.premise+'\n'+spec.disclosure+'\n#CuriosityRendered #AnimatedStory #OriginalAnimation',
        'hashtags':['CuriosityRendered','AnimatedStory','OriginalAnimation'],'disclosure':spec.disclosure,'voice':timing['model'],'brand':plan.brand,'platform_branding':{'instagram':'Curiosity Rendered'},'editorial_review_required':True,'ai_model':'DreamShaper 8 environments and '+timing['model'],'content_type':'fiction'}
    run(['-ss','1','-i',output,'-frames:v','1',folder/'thumbnail.jpg'],folder,guard)
    for i in range(3):run(['-ss',duration*(i+.5)/3,'-i',output,'-vf','scale=1080:1350:force_original_aspect_ratio=increase,crop=1080:1350','-frames:v','1',folder/f'carousel-{i+1}.jpg'],folder,guard)
    for name,data in [('quality.json',qc),('metadata.json',metadata),('transcript.json',segments)]: (folder/name).write_text(json.dumps(data,indent=2),encoding='utf8')
    return metadata,qc
