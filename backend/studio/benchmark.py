"""Small measured local visual preflight. Never downloads diffusion weights."""
from pathlib import Path
import json
import shutil
import time
from uuid import uuid4
from backend.generation.campaigns import MEDIA
from backend.generation.media import run, MediaError


def benchmark(governor):
    governor.heavy()
    folder=MEDIA/'temp'/('visual-benchmark-'+str(uuid4()));folder.mkdir(parents=True)
    results=[]
    try:
        for name,filter in [('motion_graphics','drawgrid=w=120:h=120:t=1:c=0x243855'),
                            ('frame_rate_graphics','drawgrid=w=180:h=180:t=2:c=0x30465A')]:
            start=time.monotonic()
            args=['-f','lavfi','-i','color=c=0x0B1428:s=1080x1920:r=30:d=2','-vf',filter,'-an']
            try:
                run(args+['-c:v','h264_nvenc','-preset','p4',folder/(name+'.mp4')],folder);encoder='h264_nvenc'
            except MediaError:
                run(args+['-c:v','libx264','-preset','veryfast','-threads','4',folder/(name+'.mp4')],folder);encoder='libx264'
            results.append({'option':name,'seconds':round(time.monotonic()-start,3),'frames':60,'encoder':encoder,'download_bytes':0})
        output={'measured':results,'selected':'Local procedural animation with cached LLM scene/script planning',
            'diffusion_models':'Not installed, not benchmarked, not downloaded. Small raster models require a separately approved memory/license/quality benchmark; no performance numbers invented.',
            'software_api_cost_paise':0}
        path=MEDIA/'benchmarks';path.mkdir(exist_ok=True)
        (path/'visual-generation.json').write_text(json.dumps(output,indent=2),encoding='utf8')
        return output
    finally:
        from backend.studio.service import remove_owned_tree
        if folder.exists():remove_owned_tree(folder,'temp')
