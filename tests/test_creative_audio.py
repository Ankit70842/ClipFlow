"""Changed-component checks only; no rendering or live creator/platform calls."""
import json
from pathlib import Path
import pytest
from tests.test_publishing_operations import env
from backend.studio.platform_audio import command,inspect,video_packets,source
from backend.workers.maintenance import Maintenance
from backend.studio import creative

def test_audio_command_copies_video_and_refuses_original_overwrite(env,tmp_path):
    path=env[2];args=command(path,tmp_path/'delivery.mp4')
    assert args[args.index('-c:v')+1]=='copy'
    assert args[args.index('-ar')+1]=='48000' and args[args.index('-ac')+1]=='2'
    assert not any('nvenc' in a or 'libx264' in a for a in args)
    with pytest.raises(ValueError,match='Never overwrite'):command(path,path)

def test_existing_video_packet_proof_is_read_only(env):
    path=env[2];before=path.stat();proof=video_packets(path);info=inspect(path)
    assert proof['packets']>0 and len(proof['sha256'])==64 and info['video_codec']=='h264'
    assert (path.stat().st_size,path.stat().st_mtime_ns)==(before.st_size,before.st_mtime_ns)

def test_audio_jobs_share_compatible_profile_without_touching_source(env):
    studio,row,path=env;m=Maintenance(studio.db,studio.queue,studio,None);before=path.stat()
    a=m.audio(row['id'],'facebook');b=m.audio(row['id'],'instagram')
    assert a['job_id']==b['job_id'] and b['duplicate'] and not a['ready']
    assert Path(a['output']).resolve()!=path.resolve() and path.stat().st_mtime_ns==before.st_mtime_ns

def test_creative_sample_uses_bounded_metadata_and_labels_unknowns(env,tmp_path,monkeypatch):
    studio,_,_=env;monkeypatch.setattr(creative,'ROOT',tmp_path)
    videos={};calls=[]
    class PublicMetadata:
        def verify_destination(self,cid):return {'authorized':True}
        def api(self,cid,method,url,operation,params):
            assert method=='GET';calls.append(operation)
            if operation=='creative.channels':return 200,{}, {'items':[{'id':'UC'+params['forHandle'][1:]}]}
            if operation=='creative.search':
                channel=params['channelId'];items=[]
                for n in range(params['maxResults']):
                    vid=str(len(videos)).zfill(11);videos[vid]=channel
                    items.append({'id':{'videoId':vid},'snippet':{'channelId':channel}})
                return 200,{}, {'items':items}
            return 200,{}, {'items':[{'id':vid,'snippet':{'title':'What makes an everyday object surprising?','channelId':channel,'publishedAt':'2026-01-01T00:00:00Z','description':'PRIVATE_SOURCE_SCRIPT_MUST_NOT_BE_STORED'},'statistics':{'viewCount':'2000000','likeCount':'10000'},'contentDetails':{'duration':'PT45S'},'status':{'privacyStatus':'public'}} for vid,channel in videos.items()]}
    m=Maintenance(studio.db,studio.queue,studio,PublicMetadata());queued=m.research();assert m.research()['duplicate']
    job=studio.queue.claim();assert job['id']==queued['job_id'];result=m.run(job)
    assert result['sample_cases']==18 and result['selected_creators']==7 and result['requests_total']<=20
    assert result['verified_million_view_references']==17 and result['direct_playback_reviews']==0
    report=Path(result['output']).read_text();assert 'PRIVATE_SOURCE_SCRIPT_MUST_NOT_BE_STORED' not in report
    sample=creative.snapshot(studio.db);assert len(sample['cases'])==18
    item=next(json.loads(c['analysis_json']) for c in sample['cases'] if c['id'].startswith('youtube:'))
    assert item['captions']['observed_style'] is None and item['engagement']['retention'] is None
    assert item['narration']['source_voice_performance_verified'] is False and len(calls)<=20

def test_changed_source_is_rejected_without_rewriting_media(env):
    studio,row,path=env;before=path.stat()
    with studio.db.connect() as c:c.execute('UPDATE generated_videos SET content_hash=? WHERE id=?',('0'*64,row['id']))
    with pytest.raises(ValueError,match='Source changed'):source(studio.db,row['id'])
    assert path.stat().st_mtime_ns==before.st_mtime_ns
