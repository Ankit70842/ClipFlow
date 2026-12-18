"""Event-synchronized original score/foley for arbitrary validated story plans."""
import numpy as np,wave
from backend.studio.motion_timing import phases,contact_times

def compose(timing,path,guard):
    sr=24000;n=round(timing['duration']*sr);mix=np.zeros((n,2));rng=np.random.default_rng(91)
    def tone(start,duration,freq,amp=.03,pan=0,kind='piano'):
        i=max(0,round(start*sr));count=min(n-i,round(duration*sr))
        if count<1:return
        t=np.arange(count)/sr
        if kind=='noise':a=np.convolve(rng.normal(0,1,count),np.ones(9)/9,mode='same')*np.exp(-t*16)
        elif kind=='whistle':a=np.sin(2*np.pi*(freq*t+110*t*t))*np.sin(np.pi*t/(count/sr))**2
        elif kind=='pad':a=(np.sin(2*np.pi*freq*t)+.3*np.sin(2*np.pi*freq*2.002*t))*np.minimum(t/.3,1)*np.minimum((count/sr-t)/.5,1)
        else:a=sum(np.sin(2*np.pi*freq*k*t)/k**2 for k in range(1,6))*np.minimum(t/.008,1)*np.exp(-t*3.6)
        mix[i:i+count,0]+=a*amp*(1-pan*.5);mix[i:i+count,1]+=a*amp*(1+pan*.5)
    last_environment=None
    positions={'hero':np.array([0.,0.,0.]),'visitor':np.array([-.8,1.,0.])}
    for i,s in enumerate(timing['shots']):
        guard();start,end=s['start'],s['end'];suspense=s.get('suspense',False)
        notes=[146.832,174.614,207.652] if suspense else [174.614,220,261.626]
        for j,f in enumerate(notes):tone(start,end-start+.5,f,.012,(-.5+j*.5),'pad')
        for k,t in enumerate(np.arange(start,end,.45 if suspense else .6)):
            tone(t,.8,notes[k%3]*(2 if i%2 else 1),.03,(-1)**k*.4)
        if s['environment']=='alley':
            a=round(start*sr);b=min(n,round(end*sr));noise=np.convolve(rng.normal(0,1,b-a),np.ones(40)/40,mode='same')*.018;mix[a:b,0]+=noise;mix[a:b,1]+=np.roll(noise,100)
        for e,_,phase_start,phase_end in phases(s['events'],1):
            verb=e['verb']
            event_start=start+(end-start)*phase_start;event_end=start+(end-start)*phase_end
            if verb in ('walk','run'):
                destination=np.array(e['to'],dtype=float);distance=float(np.linalg.norm(destination-positions[e['actor']]));stride=.05 if e['actor']=='visitor' else .28 if verb=='run' else .16
                for t in contact_times(event_start,event_end,distance,stride):
                    tone(t,.16,90,.045 if e['actor']=='visitor' else .1,(-1)**round(t*4)*.3,'noise');tone(t,.12,85,.015 if e['actor']=='visitor' else .035)
                positions[e['actor']]=destination
            if verb=='hide':positions[e['actor']]=np.array(e['to'],dtype=float)
            if verb=='give':positions['visitor']=positions['hero']+np.array([-.3,-.1,0])
            if verb in ('pick_up','drop','give'):tone(event_start+(event_end-event_start)*(.55 if verb=='give' else .45 if verb=='pick_up' else .3),.2,450,.07,0,'noise')
            if verb=='hide':tone(start+.2,.25,120,.1,0,'noise')
            if verb=='reveal':tone(start+.4,.18,1400,.045,0,'whistle')
            if verb=='gesture' and e['actor']=='visitor':
                for t,f in [(start+.3,1700),(start+.55,2200)]:tone(t,.18,f,.055,0,'whistle')
            if verb=='crowd':
                for j in range(12):tone(start+j*.12,.1,900+j*71,.025,(-1)**j*.65,'whistle')
            if verb=='celebrate':
                for j,f in enumerate([349.228,440,523.251,698.456]):tone(start+j*.3,1.2,f,.06)
        if last_environment and last_environment!=s['environment']:tone(start,.28,180,.035,0,'noise')
        last_environment=s['environment']
    # Speech-aware dip, stereo early reflections and a clean tail.
    for s in timing['shots']:mix[round(s['start']*sr):round(s['speech_end']*sr)]*=.6
    for delay,gain in [(.11,.15),(.23,.09)]:
        d=round(delay*sr);mix[d:]+=mix[:-d,::-1]*gain
    t=np.arange(n)/sr;mix*=np.minimum(t/.25,1)[:,None]*np.minimum((timing['duration']-t)/.5,1)[:,None]
    with wave.open(str(path),'wb') as w:w.setnchannels(2);w.setsampwidth(2);w.setframerate(sr);w.writeframes((np.clip(mix,-.9,.9)*32767).astype('<i2').tobytes())
