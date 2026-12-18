"""Optional one-phrase Turbo CPU benchmark in .tools/chatterbox, never production.
Run after caching the official ResembleAI weights; uses the built-in voice only.
"""
import json
import time
from pathlib import Path
import torch
import torchaudio
from chatterbox.tts_turbo import ChatterboxTurboTTS

ROOT=Path(__file__).resolve().parents[1]
torch.set_num_threads(4)
torch.manual_seed(12)
start=time.monotonic()
model=ChatterboxTurboTTS.from_local(ROOT/'models/chatterbox-turbo',device='cpu')
loaded=time.monotonic()-start;start=time.monotonic()
audio=model.generate('He had enough power for one more minute. The lighthouse had none.')
elapsed=time.monotonic()-start
p=ROOT/'media/cinematic/last-light';p.mkdir(parents=True,exist_ok=True)
torchaudio.save(str(p/'chatterbox-turbo.wav'),audio,model.sr)
result={'model':'Chatterbox Turbo','device':'CPU, 4 threads; not a CUDA benchmark','voice':'Official built-in conditioning, no voice cloning',
        'load_seconds':loaded,'generation_seconds':elapsed,'audio_seconds':audio.shape[-1]/model.sr,'real_time_factor':elapsed/(audio.shape[-1]/model.sr),'cost_paise':0}
(p/'turbo-benchmark.json').write_text(json.dumps(result,indent=2));print(json.dumps(result),flush=True)
