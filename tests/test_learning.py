"""Isolated learning contracts: no inference, rendering, network or account authorization."""
import json,time
from uuid import uuid4
from types import SimpleNamespace
import pytest
from tests.test_publishing_operations import env
from backend.studio.learning import DEFAULT,validate,Learning
from backend.studio.models import OriginalSpec
from backend.workers.maintenance import Maintenance

def test_parameter_bounds_and_feedback_history_prevent_known_mistakes(env):
    studio,row,_=env;l=studio.learning;channel=row['channel_id']
    with pytest.raises(ValueError):validate(DEFAULT|{'public_enabled':True})
    with pytest.raises(ValueError):l.experiment(channel,{'target_seconds':900})
    with pytest.raises(ValueError):l.experiment(channel,{'caption_size':60,'preferred_hour':21})
    l.feedback(channel,'visual:motion_graphics','Empty repetitive backgrounds do not tell the story.',2,True)
    with pytest.raises(ValueError,match='Known mistake'):l.allowed(SimpleNamespace(channel_id=channel,visual='motion_graphics'),'x')
    l.feedback(channel,'visual:motion_graphics','Use an approved cinematic workflow for this channel.',3,False)
    l.allowed(SimpleNamespace(channel_id=channel,visual='motion_graphics'),'x')
    with studio.db.connect() as c:assert c.execute("SELECT count(*) FROM learning_events WHERE kind='feedback'").fetchone()[0]==2

def test_stable_prospective_assignment_and_no_evidence_no_promotion(env):
    studio,row,_=env;l=studio.learning;ch=row['channel_id'];a=l.active(ch)
    e=l.experiment(ch,{'target_seconds':50})
    contexts=[l.context(ch,str(i)) for i in range(60)]
    assert {r['arm'] for r in contexts}=={'control','candidate'}
    assert l.context(ch,'fixed')==l.context(ch,'fixed')
    assert all(r['settings']['target_seconds']==(50 if r['arm']=='candidate' else 40) for r in contexts)
    assert l.decide(ch)['decision']=='insufficient_evidence' and l.active(ch)['id']==a['id']
    with pytest.raises(ValueError):l.context('another-channel','x',pinned_id=e['candidate_id'])

def add_sample(studio,row,sid,value,n):
    job,video=str(uuid4()),str(uuid4());now=time.time()
    job=studio.queue.enqueue('demo_success',job,duration=0)['id']
    with studio.db.connect() as c:
        c.execute("INSERT INTO generated_videos(id,source_clip_id,job_id,content_hash,media_path,commentary_text,status,created_at,updated_at) VALUES(?,?,?,?,?,?,'draft',?,?)",(video,row['source_clip_id'],job,video,'media/generated/test-'+video+'/video.mp4','test',str(now),str(now)))
        c.execute('INSERT INTO original_jobs(job_id,channel_id,fingerprint,spec_json,created_at,video_id) VALUES(?,?,?,?,?,?)',(job,row['channel_id'],job,'{}',now,video))
        context={'settings':DEFAULT,'topic':'original mystery story','applied_parameters':['caption_size']}
        c.execute('INSERT INTO learning_decisions VALUES(?,?,?,NULL,?,?,?)',(job,row['channel_id'],sid,'control',json.dumps(context),now))
        data={'views':2000,'retention':value,'quality':.9,'engagement':.03,'profit_paise':None,'technical_passed':True,'originality_reviewed':True}
        c.execute('INSERT INTO learning_outcomes VALUES(?,?,?,?,?,?,?)',(video,'youtube','test',video,sid,json.dumps(data),now))
    return video

def test_promotion_rollback_and_unique_video_evidence(env):
    studio,row,_=env;l=studio.learning;ch=row['channel_id'];parent=l.active(ch)['id']
    experiment=l.experiment(ch,{'caption_size':72});candidate=experiment['candidate_id']
    for i in range(8):add_sample(studio,row,parent,.2,i);add_sample(studio,row,candidate,.95,i)
    assert l.decide(ch)['decision']=='promote' and l.active(ch)['id']==candidate
    # Only new post-promotion videos establish decline; old experiment videos are excluded.
    for i in range(8):add_sample(studio,row,candidate,0,i)
    assert l.decide(ch)['restored']==parent and l.active(ch)['id']==parent

def test_quality_and_feedback_gate_do_not_invent_creative_observations(env):
    studio,row,_=env
    with studio.db.connect() as c:r=c.execute('SELECT qc_json,manifest_json,metadata_json FROM original_artifacts WHERE video_id=?',(row['id'],)).fetchone()
    qc,manifest,metadata=map(json.loads,r)
    result=studio.learning.evaluate(row,metadata,qc,manifest)
    assert result['technical_passed'] and result['creative_estimates']['narration']['score'] is None
    assert result['originality']['external_similarity']=='unknown'
    with pytest.raises(ValueError,match='technical gate'):studio.learning.gate(row,metadata,qc|{'subtitle_cues':0},manifest)
    studio.learning.feedback(row['channel_id'],'video:'+row['id'],'Narration needs a proper listening review before upload.',2,True)
    with pytest.raises(ValueError,match='feedback blocks'):studio.learning.gate(row,metadata,qc,manifest)

def test_cached_research_is_ingested_as_hypothesis_and_resources_persist(env):
    studio,row,_=env;m=Maintenance(studio.db,studio.queue,studio,None);job=m.research()['job_id']
    with studio.db.connect() as c:
        c.execute('INSERT INTO creative_studies VALUES(?,?,?,?)',(job,json.dumps({'sample_cases':18,'direct_playback_reviews':0}),'not-read.json',time.time()))
    studio.learning.ingest()
    snapshot=studio.learning.snapshot();external=[r for r in snapshot['memory'] if r['kind']=='external_research']
    assert external and json.loads(external[0]['data_json'])['abstract_recipes']
    assert 'hypothesis' in external[0]['data_json']
    with studio.db.connect() as c:j=c.execute('SELECT job_id FROM original_jobs LIMIT 1').fetchone()[0]
    studio.learning.resources(j,3,1,1000);studio.learning.resources(j,4,2,2000)
    with studio.db.connect() as c:d=json.loads(c.execute('SELECT data_json FROM learning_resources WHERE job_id=?',(j,)).fetchone()[0])
    assert d['wall_seconds']==7 and d['attempts']==2 and d['electricity_cost_paise'] is None

def test_scheduling_uses_versioned_strategy_without_mutating_safeguards(env):
    from backend.studio.publishing import choose_time
    studio,row,_=env;ch=row['channel_id'];l=studio.learning
    active=l.active(ch)
    with studio.db.connect() as c:
        c.execute('UPDATE learning_strategies SET config_json=? WHERE id=?',(json.dumps(DEFAULT|{'preferred_hour':21}),active['id']))
        c.execute("INSERT INTO publishing_profiles(key,channel_id) VALUES('youtube:learning-test',?)",(ch,))
        policy=c.execute('SELECT config_json FROM studio_policy').fetchone()[0]
    result=choose_time(studio.db,'youtube:learning-test',ch)
    assert 'strategy' in str(result)
    with studio.db.connect() as c:assert c.execute('SELECT config_json FROM studio_policy').fetchone()[0]==policy

def test_future_generation_pins_candidate_settings_without_generating_media(env,monkeypatch):
    studio,row,_=env;ch=row['channel_id'];e=studio.learning.experiment(ch,{'caption_size':72})
    spec=OriginalSpec(channel_id=ch,topic='An original evidence supported topic',research_evidence='Reviewed evidence for an original topic.',strategy_ref=e['candidate_id'],
       sources=[{'url':'https://www.nasa.gov/a','excerpt':'A source excerpt long enough for validation.'},{'url':'https://www.esa.int/b','excerpt':'Another independently verified source excerpt.'}],
       facts=[{'claim':'An evidence supported original fact.','sources':[0,1]},{'claim':'A second supported original fact.','sources':[0,1]}])
    monkeypatch.setattr(studio,'research',lambda spec:[{'verified':True}]);monkeypatch.setattr(studio.governor,'reserve',lambda *a:None);monkeypatch.setattr(studio.governor,'spend',lambda *a:None)
    queued=studio.queue_original(spec)
    with studio.db.connect() as c:
        decision=c.execute('SELECT * FROM learning_decisions WHERE job_id=?',(queued['job_id'],)).fetchone()
    assert decision['strategy_id']==e['candidate_id'] and json.loads(decision['context_json'])['settings']['caption_size']==72
    assert studio.queue_original(spec)['duplicate']
    from backend.studio.story_pipeline import captions
    path=studio.db.path.parent/'caption-test.ass'
    captions([{'words':[{'word':'Original','start':0,'end':1}]}],path,2,font_size=72)
    assert 'Style: Words,Segoe UI,72,' in path.read_text()

def test_only_mature_public_analytics_enter_learning_with_missing_money_preserved(env):
    studio,row,_=env;l=studio.learning;ch=row['channel_id'];context=l.context(ch,'metrics','original topic');l.record(row['job_id'],ch,context)
    with studio.db.connect() as c:
        r=c.execute('SELECT qc_json,manifest_json,metadata_json FROM original_artifacts WHERE video_id=?',(row['id'],)).fetchone()
        c.execute('UPDATE original_artifacts SET reviewed_hash=? WHERE video_id=?',(row['content_hash'],row['id']))
        c.execute("INSERT INTO social_connections VALUES('learn-social',?,'instagram','test','test','{}','identity_verified',0,NULL)",(ch,))
        c.execute("INSERT INTO social_outbox VALUES('learn-out','learn-social',?,'reel',0,'dry_run','{}','learn-external',NULL,0)",(row['id'],))
        metric={'views':1500,'average_percentage_viewed':75,'likes':80,'comments':5,'published_at':time.time()-7.5*86400,'estimated_revenue':None}
        c.execute('INSERT INTO publishing_metrics VALUES(?,?,?,?,?)',('instagram','learn-social','learn-external',json.dumps(metric),time.time()))
    qc,manifest,metadata=map(json.loads,r);l.evaluate(row,metadata,qc,manifest)
    l.feedback(ch,'video:'+row['id'],'Original story and quality reviewed for this exact output.',4)
    l.ingest_metrics()
    with studio.db.connect() as c:
        assert not c.execute('SELECT 1 FROM learning_outcomes').fetchone()
        c.execute("UPDATE social_outbox SET status='published' WHERE id='learn-out'")
    l.ingest_metrics();l.ingest_metrics()
    with studio.db.connect() as c:
        outcomes=c.execute('SELECT data_json FROM learning_outcomes').fetchall()
    assert len(outcomes)==1
    result=json.loads(outcomes[0][0]);assert result['retention']==.75 and result['estimated_revenue'] is None and result['contribution_score'] is None
