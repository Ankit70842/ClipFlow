"""Explicit one-time public model setup; application inference never downloads models."""
import os
from pathlib import Path
os.environ['HF_HUB_DISABLE_TELEMETRY']='1'
os.environ['HF_HUB_DISABLE_XET']='1'
from huggingface_hub import hf_hub_download,snapshot_download,list_repo_files
import urllib.request

root=Path(__file__).resolve().parents[1]/'models'
root.mkdir(exist_ok=True)
snapshot_download('Systran/faster-whisper-tiny',local_dir=root/'whisper-tiny',token=False,
    allow_patterns=['model.bin','config.json','tokenizer.json','vocabulary.txt','preprocessor_config.json'])
target=root/'qwen-0.5b-q4.gguf'
if not target.exists():
    repo='Qwen/Qwen2.5-0.5B-Instruct-GGUF'
    file=next(f for f in list_repo_files(repo,token=False) if f.lower().endswith('q4_k_m.gguf'))
    downloaded=Path(hf_hub_download(repo,file,local_dir=root/'qwen-download',token=False))
    downloaded.replace(target)
face=root/'face_detection_yunet.onnx'
if not face.exists():
    urllib.request.urlretrieve('https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx',face)
print('Ready: Whisper tiny + Qwen 0.5B Q4_K_M. No account or runtime network required.')
