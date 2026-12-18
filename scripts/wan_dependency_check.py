"""Import-only preflight. Never loads model weights, downloads files or starts generation."""
import importlib,importlib.metadata,json,sys
from pathlib import Path
role,output=sys.argv[1:3]
modules={'coordinator':['PIL.Image','numpy','av','imageio_ffmpeg'],
         'wangp':['torch','torchvision','torchaudio','PIL.Image','numpy','av','diffusers','transformers','accelerate','safetensors','gradio','optimum.quanto','sentencepiece','einops','cv2','scipy','mmgp.offload']}[role]
if role=='wangp':sys.path.insert(0,sys.argv[3])
errors=[]
for name in modules:
    try:importlib.import_module(name)
    except Exception as e:errors.append({'module':name,'type':type(e).__name__,'error':str(e)[:500]})
try:pillow=importlib.metadata.version('Pillow')
except importlib.metadata.PackageNotFoundError:pillow=None
Path(output).write_text(json.dumps({'python':sys.executable,'role':role,'pillow_version':pillow,'checked':modules,'errors':errors},indent=2),encoding='utf8')
# Caller reads the full report, distinguishes Pillow from other dependency errors,
# and performs at most the explicitly authorized missing-Pillow installation.
