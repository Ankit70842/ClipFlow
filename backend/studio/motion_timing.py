"""Shared per-actor action scheduling and distance-based gait timing.

Different actors can act together. A single actor completes ordered actions
before starting the next, so pickup cannot race its following run/handover.
No Blender dependency: the same schedule drives animation and sound contacts.
"""
from collections import Counter
import math

def phases(events,progress):
    totals=Counter(e['actor'] for e in events);seen=Counter();out=[]
    for event in events:
        actor=event['actor'];rank=seen[actor];seen[actor]+=1;n=totals[actor]
        out.append((event,max(0,min(1,progress*n-rank)),rank/n,(rank+1)/n))
    return out

def active(events,actor,progress):
    sequence=[item for item in phases(events,progress) if item[0]['actor']==actor]
    if not sequence:return ({'actor':actor,'verb':'idle','target':'prize','mood':'neutral'},progress,0,1)
    return next((item for item in sequence if item[1]<1),sequence[-1])

def smooth(t):return t*t*(3-2*t)

def contact_times(start,end,distance,stride):
    """Foot plants occur every two stride amplitudes along the actual path."""
    if distance<=0 or end<=start:return []
    out=[]
    for k in range(1,int(distance/(2*stride))+1):
        fraction=min(1,k*2*stride/distance);lo,hi=0.,1.
        for _ in range(22):
            mid=(lo+hi)/2
            if smooth(mid)<fraction:lo=mid
            else:hi=mid
        out.append(start+(end-start)*(lo+hi)/2)
    return out
