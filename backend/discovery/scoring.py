"""Heuristic entertainment signal, never a rights verdict or a virality prediction."""
import math
from backend.discovery.config import DEFAULT_WEIGHTS


def clamp(value):
    return max(0.,min(1.,value))


def score_clip(*,views=None,age_hours=None,velocity=None,likes=None,comments=None,audience=None,
               duration=None,category_relevance=1,reliability=.8,metadata_quality=.5,saturation=0,weights=None):
    weights=weights or DEFAULT_WEIGHTS
    if set(weights)!=set(DEFAULT_WEIGHTS) or any(not math.isfinite(v) or v<0 for v in weights.values()) or sum(weights.values())<=0:
        raise ValueError('Invalid scoring weights')
    supplied=[views,age_hours,velocity,likes,comments,audience,duration,category_relevance,reliability,metadata_quality,saturation]
    if any(v is not None and (not math.isfinite(v) or v<0) for v in supplied):
        raise ValueError('Scoring metrics must be finite and nonnegative')
    engagement=((likes or 0)+(comments or 0))/views if views and (likes is not None or comments is not None) else None
    # Fixed denominator: missing engagement contributes zero and lowers confidence.
    signals={
        'views':None if views is None else clamp(math.log10(1+views)/6),
        'velocity':None if velocity is None else clamp(math.log10(1+velocity)/4),
        'freshness':None if age_hours is None else 2**(-age_hours/24),
        'engagement':None if engagement is None else clamp(engagement/.08),
        'relative':None if not audience or views is None else clamp(math.log10(1+views/audience)/math.log10(11)),
        'duration':None if duration is None else (1 if 15<=duration<=60 else clamp(1-abs(duration-37.5)/150)),
        'category':clamp(category_relevance),'reliability':clamp(reliability),
        'metadata':clamp(metadata_quality),'novelty':1-clamp(saturation)}
    total=sum(weights.values())
    components={name:{'value':None if value is None else round(value,4),'weight':weight,
        'points':round((value or 0)*weight/total*100,2),'missing':value is None}
        for (name,value),weight in ((item,weights[item[0]]) for item in signals.items())}
    return {'score':round(min(100,sum(c['points'] for c in components.values())),2),
            'trend':'emerging' if age_hours is not None and age_hours<=24 and velocity is not None and velocity>=1000 and views is not None and audience and views/audience>=.5 else 'not_emerging',
            'confidence':round(sum(weights[k] for k,v in signals.items() if v is not None)/total,3),
            'components':components,'velocity_basis':'observed delta' if velocity is not None else 'unavailable',
            'missing':[k for k,v in signals.items() if v is None]}


def creator_score(creator, now, relevance=1, clip_signal=None):
    metrics=[(relevance,.2),(creator.suitability,.2),
        (None if creator.last_active is None else 2**(-max(0,now-creator.last_active)/86400),.15),
        (None if creator.audience is None else clamp(math.log10(creator.audience+1)/6),.1),
        (None if creator.frequency is None else clamp(creator.frequency/7),.1),
        (None if creator.growth is None else clamp(creator.growth/.2),.1),(clip_signal,.15)]
    return round(sum((value or 0)*weight*100 for value,weight in metrics),2)
