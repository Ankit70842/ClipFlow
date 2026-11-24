from backend.discovery.scoring import score_clip


def test_fast_recent_clip_outranks_old_total_views_without_fake_metrics():
    recent=score_clip(views=12000,age_hours=2,velocity=6000,likes=None,comments=None,audience=5000,duration=35,category_relevance=1,reliability=1,metadata_quality=1,saturation=0)
    old=score_clip(views=1000000,age_hours=120,velocity=40,likes=15000,comments=500,audience=500000,duration=80,category_relevance=1,reliability=1,metadata_quality=1,saturation=.6)
    assert recent['score']>old['score']
    assert recent['components']['engagement']['value'] is None
    assert recent['components']['engagement']['points']==0
    assert recent['trend']=='emerging' and old['trend']=='not_emerging'
    assert 0<=recent['score']<=100
