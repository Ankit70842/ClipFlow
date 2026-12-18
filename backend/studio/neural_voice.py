"""Small offline neural narrator. Deliberate per-beat delivery, no voice cloning."""
from pathlib import Path
import json
import time
import wave
import numpy as np

ROOT=Path(__file__).resolve().parents[2]

def write_wave(path,audio,rate=24000):
    with wave.open(str(path),'wb') as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(rate)
        w.writeframes((np.clip(audio,-1,1)*32767).astype('<i2').tobytes())

def narrator():
    import onnxruntime as ort
    from kokoro_onnx import Kokoro
    options=ort.SessionOptions();options.intra_op_num_threads=4;options.inter_op_num_threads=1
    session=ort.InferenceSession(str(ROOT/'models/kokoro/model.onnx'),sess_options=options,providers=['CPUExecutionProvider'])
    return Kokoro.from_session(session,str(ROOT/'models/kokoro/voices.bin'))

def speak_story(story,folder,guard=lambda:None):
    start=time.monotonic();model=narrator();chunks=[np.zeros(6000,dtype=np.float32)];timeline=[];cursor=.25
    for shot in story['shots']:
        guard();audio,rate=model.create(shot['text'],voice=story['voice'],speed=shot.get('speed',.96),lang='en-gb')
        guard();speech=len(audio)/rate;pause=shot.get('pause',.5)
        timeline.append(dict(shot,start=cursor,end=cursor+speech+pause,speech_end=cursor+speech))
        chunks.extend([audio,np.zeros(round(pause*rate),dtype=np.float32)]);cursor+=speech+pause
    write_wave(Path(folder)/'narration.wav',np.concatenate(chunks))
    result={'model':'Kokoro-82M int8 ONNX','voice':story['voice'],'device':'CPU, 4 threads','seconds':round(time.monotonic()-start,3),'duration':cursor,'shots':timeline}
    (Path(folder)/'story-timing.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    return result

def benchmark(folder):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True);begin=time.monotonic();model=narrator();load=time.monotonic()-begin;result=[]
    text='He had enough power for one more minute. The lighthouse had none.'
    for voice,lang in [('bm_george','en-gb'),('af_heart','en-us')]:
        start=time.monotonic();audio,rate=model.create(text,voice=voice,speed=.94,lang=lang);elapsed=time.monotonic()-start
        write_wave(folder/(voice+'.wav'),audio,rate)
        result.append({'voice':voice,'generation_seconds':round(elapsed,3),'audio_seconds':len(audio)/rate,'real_time_factor':elapsed/(len(audio)/rate)})
    data={'kokoro_load_seconds':load,'measurements':result,'cost_paise':0}
    (folder/'voice-benchmark.json').write_text(json.dumps(data,indent=2));return data
