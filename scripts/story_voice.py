"""Isolated, cached Turbo narrator for event-based stories. Never downloads models."""
import sys,json,time,wave
from pathlib import Path
import numpy as np
import torch
from chatterbox.tts_turbo import ChatterboxTurboTTS

ROOT=Path(__file__).resolve().parents[1];folder=Path(sys.argv[1]);story=json.loads((folder/'story-plan.json').read_text())
torch.set_num_threads(4);torch.manual_seed(story['seed']);start=time.monotonic()
model=ChatterboxTurboTTS.from_local(ROOT/'models/chatterbox-turbo',device='cpu');rate=model.sr
chunks=[np.zeros(round(.15*rate),np.float32)];cursor=.15;shots=[]
for i,shot in enumerate(story['shots']):
    f=folder/f'voice-beat-{i:02d}.wav'
    if f.exists():
        with wave.open(str(f),'rb') as w:a=np.frombuffer(w.readframes(w.getnframes()),'<i2').astype(np.float32)/32768
    else:
        a=model.generate(shot.get('delivery') or shot['text']).numpy().reshape(-1)
        temp=f.with_suffix('.part.wav')
        with wave.open(str(temp),'wb') as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(rate);w.writeframes((np.clip(a,-1,1)*32767).astype('<i2').tobytes())
        temp.replace(f)
    pause=shot.get('pause',.2);speech=len(a)/rate
    shots.append(dict(shot,start=cursor,speech_end=cursor+speech,end=cursor+speech+pause));chunks.extend([a,np.zeros(round(pause*rate),np.float32)]);cursor+=speech+pause
audio=np.concatenate(chunks)
with wave.open(str(folder/'narration.part.wav'),'wb') as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(rate);w.writeframes((np.clip(audio,-1,1)*32767).astype('<i2').tobytes())
(folder/'narration.part.wav').replace(folder/'narration.wav')
(folder/'story-timing.json').write_text(json.dumps({'model':'Chatterbox Turbo, built-in voice; no cloning','duration':cursor,'seconds':time.monotonic()-start,'shots':shots},indent=2),encoding='utf8')
print('Narration complete',cursor,flush=True)
