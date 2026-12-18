"""One real original-asset discovery → selection → ASR/AI/TTS → render → QC test."""
from pathlib import Path
import json
import time
import cv2
import numpy as np
from backend.database import Database
from backend.workers.queue import Queue
from backend.discovery.engine import DiscoveryEngine
from backend.discovery.permissions import PermissionChange
from backend.discovery.selection import select_candidates
from backend.generation.campaigns import Campaign,ROOT,MEDIA
from backend.generation.media import run,probe
from backend.generation.ai import speak
from backend.generation.pipeline import Pipeline


def main(run_id=None):
    source_name='validation-'+run_id if run_id else 'milestone-demo'
    source_dir=MEDIA/source_name
    source_dir.mkdir(parents=True,exist_ok=True)
    voice=source_dir/'original.wav'
    text=('This is an original ClipFlow practice demonstration. Watch how the player slows down before the corner. '
          'Rushing straight ahead gives the opponent an easy target. Instead, the player waits behind cover and listens. '
          'Now the footsteps reveal which direction the opponent is approaching. That small pause changes the whole encounter. '
          'Wow, the player changes position, checks the second angle, and gets a clean opening. '
          'The important lesson is that information can matter more than raw speed. Staying patient creates a safer decision. '
          'Notice the reaction after the final move. The surprise comes from waiting for the right moment rather than guessing. '
          'This footage and its narration were made specifically to test an authorized local content workflow.')
    speak(text,voice,lambda:None)
    image=np.full((100,200,3),(30,55,35),np.uint8)
    cv2.putText(image,'CLIPFLOW',(12,60),cv2.FONT_HERSHEY_SIMPLEX,.7,(190,235,200),2)
    cv2.imwrite(str(source_dir/'logo.png'),image)
    run(['-f','lavfi','-i','sine=frequency=220:sample_rate=16000:duration=80','-f','lavfi','-i','sine=frequency=330:sample_rate=16000:duration=80',
         '-filter_complex','[0:a][1:a]amix=inputs=2,volume=0.12',source_dir/'original-music.wav'],source_dir)
    source=source_dir/'original-practice.mp4'
    args=['-f','lavfi','-i','testsrc2=size=960x540:rate=24:duration=72','-i',voice,
        '-vf','drawbox=x=15:y=15:w=220:h=140:color=0x22392b:t=fill',
        '-af','apad','-t',72,'-c:a','aac','-pix_fmt','yuv420p','-c:v','h264_nvenc','-preset','p4',source]
    try:
        run(args,source_dir)
    except Exception:
        run(args[:-5]+['-c:v','libx264','-preset','veryfast',source],source_dir)
    source.with_suffix('.mp4.clipflow.json').write_text(json.dumps({'creator':'ClipFlow Original Test Studio','title':'Original practice: patience creates an opening',
        'duration':72,'published_at':time.time(),'category':'gaming','language':'en'}))
    path=ROOT/('data/validation-'+run_id+'/generation.db' if run_id else 'data/generation-demo.db')
    if path.exists():
        raise RuntimeError('This test uses a new isolated database; choose another name rather than deleting user data')
    db=Database(path);db.migrate();queue=Queue(db);queue.control('start')
    campaign=Campaign(name='Original demo campaign',brief='Explain why patience, cover and listening create a better tactical decision. This is an original abstract practice demonstration, not a real streamer match.',
        max_duration=30,commentary=not bool(run_id),narration=not bool(run_id),captions=True,layout='auto',watermark='ClipFlow · Original validation',
        logo=source_name+'/logo.png',logo_evidence='Original test logo created by ClipFlow',music=source_name+'/original-music.wav',
        music_evidence='Original synthesized test tones created by ClipFlow',hashtags=['ClipFlow','OriginalDemo'],attribution='Original footage: ClipFlow Test Studio',disclosure='AI-assisted original demo')
    from backend.workers.queue import timestamp
    with db.connect() as conn:
        conn.execute('INSERT INTO campaigns VALUES(?,?,?,?,?,?)',('demo-campaign',campaign.name,campaign.model_dump_json(),1,timestamp(),timestamp()))
    engine=DiscoveryEngine(db,queue)
    engine.configure(engine.config().model_copy(update={'min_score':0}))
    engine.configure_provider('local',True,local_folder=source_name)
    engine.discover_now('local')
    job=queue.claim();engine.run(job);queue.finish(job)
    clip=engine.clips(provider='local')['items'][0]
    engine.permissions.update(clip['streamer_id'],PermissionChange(status='authorized',evidence='Original synthetic video, synthesized audio, original logo and SAPI narration created for this milestone test; commercial reuse and commentary authorized by the test asset author.',platforms=['youtube'],commercial_reuse=True,commentary_allowed=True))
    assert select_candidates(db,engine.config(),time.time)==1
    pipeline=Pipeline(db,queue)
    assert pipeline.schedule()==1
    job=queue.claim()
    started=time.monotonic()
    result=pipeline.run(job)
    queue.finish(job)
    result['test_wall_seconds']=round(time.monotonic()-started,2)
    result['database']=str(path)
    result['fresh_source_and_render']=bool(run_id)
    result['validation_only']=bool(run_id)
    result['output_probe']=probe(result['path'])
    assert result['qc']['passed'] and result['output_probe']['width']==1080 and result['output_probe']['height']==1920
    queue.control('emergency_stop')
    (ROOT/'docs'/('production-generation-result.json' if run_id else 'generation-result.json')).write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    import argparse
    from uuid import uuid4
    parser=argparse.ArgumentParser();parser.add_argument('--fresh',action='store_true')
    args=parser.parse_args()
    main(uuid4().hex[:10] if args.fresh else None)
