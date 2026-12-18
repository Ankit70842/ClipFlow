import pytest
from pydantic import ValidationError
from backend.studio.story_engine import StoryRequest,StoryPlan,plan_story,as_spec
from backend.studio.models import OriginalSpec
from backend.studio.story_pipeline import captions,cache_key

def test_different_plans_compile_without_video_specific_code():
    a=plan_story(StoryRequest(seed=260126,style='cinematic',visitor='mouse',setting='bakery',prize='cake'))
    b=plan_story(StoryRequest(seed=42,visitor='bird',setting='garden',style='storybook',motif='unexpected_guest',prize='pie'))
    assert a.motif!=b.motif and a.characters!=b.characters and a.style!=b.style
    assert cache_key(a)!=cache_key(b)
    for plan in [a,b]:
        spec=OriginalSpec.model_validate(as_spec(plan));assert spec.story_plan['brand']=='Curiosity Rendered'
        assert any(e.verb=='run' for s in plan.shots for e in s.events)
        assert any(e.verb=='give' for s in plan.shots for e in s.events)

def test_narration_cannot_be_swapped_without_matching_its_scene_plan():
    spec=as_spec(plan_story(StoryRequest()));spec['script']='A different event that the video does not depict.'
    with pytest.raises(ValidationError,match='narration must match'):OriginalSpec.model_validate(spec)
    spec=as_spec(plan_story(StoryRequest()));spec['footage']='campaigns/cnpl/source.mp4'
    with pytest.raises(ValidationError):OriginalSpec.model_validate(spec)

def test_ownership_and_supported_actions_fail_closed():
    p=plan_story(StoryRequest()).model_dump()
    p['shots'][0]['events']=[{'verb':'give','actor':'hero','target':'prize','mood':'happy','to':[0,0,0]}]
    with pytest.raises(ValidationError,match='before picking'):StoryPlan.model_validate(p)
    p=plan_story(StoryRequest()).model_dump();p['shots'][0]['events'][0]['verb']='fly_to_mars'
    with pytest.raises(ValidationError):StoryPlan.model_validate(p)

def test_large_branded_captions_have_no_overlap(tmp_path):
    words=[{'word':word,'start':i*.2,'end':i*.2+.2} for i,word in enumerate('A monster reached for the last cake'.split())]
    p=tmp_path/'captions.ass';c=captions([{'words':words}],p,2)
    assert all(a['end']<=b['start'] for a,b in zip(c,c[1:]))
    assert 'Curiosity' not in p.read_text() and 'CURIOSITY RENDERED' in p.read_text()
    assert 'Segoe UI,76' in p.read_text()

def test_narrated_motion_cannot_silently_render_as_idle():
    p=plan_story(StoryRequest(seed=42)).model_dump();p['shots'][1]['events']=[{'actor':'hero','verb':'pick_up','target':'prize','mood':'afraid','to':[0,0,0]}]
    with pytest.raises(ValidationError,match='absent'):StoryPlan.model_validate(p)

def test_local_renderer_guard_interrupts_a_running_child(tmp_path):
    import sys,time
    from backend.studio.local_process import execute
    from backend.generation.media import Interrupted
    start=time.monotonic();calls=[]
    def guard():
        calls.append(1)
        if len(calls)>3:raise Interrupted('Emergency stop')
    with pytest.raises(Interrupted):execute([sys.executable,'-c','import time;time.sleep(30)'],tmp_path,guard,'child.log')
    assert time.monotonic()-start<4

def test_delivery_changes_pauses_not_story_events():
    p=plan_story(StoryRequest(seed=42)).model_dump();text=p['shots'][0]['text'];p['shots'][0]['delivery']=text.replace(' ','... ',1)
    StoryPlan.model_validate(p)
    p['shots'][0]['delivery']='A different claim not present in the scene'
    with pytest.raises(ValidationError,match='never the words'):StoryPlan.model_validate(p)

def test_speech_comparison_preserves_common_letters_in_long_narration():
    from backend.studio.story_pipeline import script_similarity
    text='The mouse stepped into the light. '*20
    assert script_similarity(text,text.replace('mouse','mouze',1))>.99
    assert script_similarity(text,'A completely different story about spaceships.')<.5

def test_caption_script_alignment_keeps_timing_and_corrects_small_asr_errors():
    from backend.studio.story_pipeline import align_caption_script
    script=('The visitor walked into the warm light and held a candle. '*4)+'The mouse shook its head and whistled.'
    raw=script.replace('its head','a Ted').split();words=[{'word':w,'start':i*.2,'end':(i+1)*.2} for i,w in enumerate(raw)]
    segments,changes=align_caption_script([{'words':words}],script)
    assert ' '.join(w['word'] for w in segments[0]['words'])==script
    assert segments[0]['words'][-1]['end']==words[-1]['end'] and changes

def test_actor_actions_complete_in_order_while_other_actors_act_together():
    from backend.studio.motion_timing import phases,active
    events=[{'actor':'hero','verb':'pick_up'},{'actor':'hero','verb':'run'},{'actor':'visitor','verb':'look'}]
    a=phases(events,.3)
    assert a[0][1]==pytest.approx(.6) and a[1][1]==0 and a[2][1]==.3
    assert active(events,'hero',.3)[0]['verb']=='pick_up'
    assert active(events,'hero',.7)[0]['verb']=='run'
    assert active(events,'hero',1)[1]==1

def test_foot_contacts_follow_smoothed_travel_distance():
    from backend.studio.motion_timing import contact_times,smooth
    contacts=contact_times(4,7,2,.28)
    assert len(contacts)==3 and all(4<t<7 for t in contacts)
    for k,t in enumerate(contacts,1):assert smooth((t-4)/3)*2==pytest.approx(k*.56,abs=1e-6)
    assert contact_times(1,1,2,.28)==[]

def test_automatic_plans_vary_cast_sets_props_and_style():
    plans=[plan_story(StoryRequest(seed=i)) for i in range(12)]
    assert len({p.characters['visitor'].kind for p in plans})==2
    assert len({p.shots[0].environment for p in plans})==2
    assert len({p.style for p in plans})==3
    assert len({p.prize for p in plans})==3
    for p in plans:OriginalSpec.model_validate(as_spec(p))
