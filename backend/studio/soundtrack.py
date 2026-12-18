"""Original, deterministic score and foley; no third-party recordings."""
import wave
import numpy as np

def compose(timing,path,guard=lambda:None):
    sr=24000;n=round(timing['duration']*sr);rng=np.random.default_rng(73)
    t=np.arange(n)/sr;mix=np.zeros((n,2),dtype=np.float64)
    def add(start,duration,freq,amp,pan=0,kind='pluck'):
        i=round(start*sr);count=min(round(duration*sr),n-i)
        if count<=0 or i<0:return
        x=np.arange(count)/sr
        if kind=='pad':
            env=np.minimum(x/.8,1)*np.minimum((count/sr-x)/1.2,1)
            a=(np.sin(2*np.pi*freq*x)+.25*np.sin(2*np.pi*(freq*2+.3)*x))*env
        elif kind=='noise':
            a=rng.normal(0,1,count)*np.exp(-x*12);a=np.convolve(a,np.ones(12)/12,mode='same')
        else:
            a=sum((1/k**1.8)*np.sin(2*np.pi*freq*k*x) for k in range(1,5))*np.exp(-x*2.2)*np.minimum(x/.012,1)
        mix[i:i+count,0]+=a*amp*(1-pan*.45);mix[i:i+count,1]+=a*amp*(1+pan*.45)
    # Suspended D minor resolves toward an open F major at the gift.
    chords=[(146.832,174.614,220),(130.813,164.814,195.998),(116.541,146.832,174.614),(130.813,174.614,220)]
    for i,s in enumerate(timing['shots']):
        guard();chord=chords[i%4] if i<5 else (130.813,174.614,220)
        for j,f in enumerate(chord):add(s['start'],s['end']-s['start']+1,f,.018,(-.6+j*.6),'pad')
        if i>0:
            for step in range(int((s['end']-s['start'])/.7)):
                add(s['start']+step*.7,2.5,chord[step%3]*2,.025 if i<5 else .04,(-1)**step*.5)
    # Gentle higher melody, only at turning points; a tonal ending rather than an endless loop.
    for start,notes in [(timing['shots'][4]['start'],[440,391.995,349.228]),(timing['shots'][6]['start'],[349.228,440,523.251,698.456])]:
        for j,f in enumerate(notes):add(start+j*.85,3,f,.038,.15)
    noise=rng.normal(0,1,n)
    wind=np.convolve(noise,np.ones(130)/130,mode='same')
    sea=np.convolve(rng.normal(0,1,n),np.ones(35)/35,mode='same')
    environment=(wind*.07+sea*.025*(.7+.3*np.sin(t*1.2)))
    interior=(t>=timing['shots'][3]['start'])&(t<timing['shots'][6]['start'])
    environment[interior]*=.25
    mix[:,0]+=environment;mix[:,1]+=np.roll(environment,241)
    bridge=timing['shots'][2]
    for step in np.arange(bridge['start'],bridge['end'],.43):
        add(step,.25,90,.13,(-1)**round(step*2)*.25,'noise');add(step,.16,72,.035)
    gift=timing['shots'][5]
    add(gift['start']+1.5,.3,800,.08,0,'noise')
    for j in range(3):add(gift['end']-.6+j*.15,1,440*2**(j/12),.045)
    # Short stereo room tail.
    for delay,gain in [(.13,.17),(.27,.11),(.41,.07)]:
        offset=round(delay*sr);mix[offset:]+=mix[:-offset,::-1]*gain
    # Keep sound design under speech while allowing the final reveal to breathe.
    duck=np.ones(n)
    for s in timing['shots']:duck[round(s['start']*sr):round(s['speech_end']*sr)]=.63
    mix*=duck[:,None]*np.minimum(t/1,1)[:,None]*np.minimum((timing['duration']-t)/1.2,1)[:,None]
    with wave.open(str(path),'wb') as w:
        w.setnchannels(2);w.setsampwidth(2);w.setframerate(sr);w.writeframes((np.clip(mix,-.8,.8)*32767).astype('<i2').tobytes())
