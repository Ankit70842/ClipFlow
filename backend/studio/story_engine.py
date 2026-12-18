"""Offline story grammar -> validated action/shot graph, independent of Codex.

Stories bind reusable roles, environments and motion primitives. Narration is
compiled from the same events as animation; unsupported actions fail closed.
"""
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field,model_validator
import hashlib,json,random,secrets,re

class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)

class Character(Strict):
    kind:Literal['human','mouse','bird']='human'
    name:str=Field(min_length=2,max_length=40)
    color:str=Field(pattern=r'^#[0-9a-fA-F]{6}$',default='#db773a')

class Event(Strict):
    actor:Literal['hero','visitor']='hero'
    verb:Literal['idle','walk','run','pick_up','drop','hide','gesture','look','reveal','give','celebrate','crowd']='idle'
    target:Literal['prize','tool','candle','hero','visitor','exit']='prize'
    mood:Literal['neutral','afraid','surprised','angry','happy','curious']='neutral'
    to:tuple[float,float,float]=(0,0,0)
    @model_validator(mode='after')
    def bounded(self):
        if any(abs(x)>6 for x in self.to):raise ValueError('Action coordinates outside the safe stage')
        if self.verb in ('pick_up','drop','give') and self.target not in ('prize','tool','candle'):
            raise ValueError('Object interactions require an implemented prop, never a character')
        if self.verb=='give' and (self.actor!='hero' or self.target!='prize'):
            raise ValueError('This handover profile supports the hero giving the prize to the visitor')
        if self.actor=='visitor' and self.verb not in ('idle','walk','gesture','look','reveal','crowd'):
            raise ValueError('That motion has no visitor rig profile')
        if self.verb=='crowd' and self.actor!='visitor':raise ValueError('Crowd requires the visitor profile')
        return self

class Beat(Strict):
    text:str=Field(min_length=5,max_length=220)
    delivery:str | None=Field(default=None,max_length=260)
    environment:Literal['bakery','alley','rooftop','garden']='bakery'
    camera:Literal['close','wide','low','over_shoulder','tracking','insert']='wide'
    events:list[Event]=Field(min_length=1,max_length=3)
    pause:float=Field(default=.25,ge=0,le=1)
    suspense:bool=False
    shadow:bool=False

class StoryPlan(Strict):
    version:int=2
    title:str=Field(min_length=5,max_length=100)
    premise:str=Field(min_length=15,max_length=500)
    motif:Literal['shadow_chase','unexpected_guest','original']='shadow_chase'
    style:Literal['cinematic','storybook','noir']='cinematic'
    seed:int=Field(ge=0,le=2**31-1)
    brand:str='Curiosity Rendered'
    characters:dict[str,Character]
    prize:Literal['cake','pie','bread']='cake'
    voice_engine:Literal['kokoro','chatterbox_turbo']='chatterbox_turbo'
    shots:list[Beat]=Field(min_length=8,max_length=16)
    @model_validator(mode='after')
    def continuity(self):
        if set(self.characters)!={'hero','visitor'}:raise ValueError('Cast requires hero and visitor')
        if self.characters['hero'].kind!='human':raise ValueError('This motion profile currently requires the licensed human hero rig')
        if not 75<=sum(len(s.text.split()) for s in self.shots)<=145:raise ValueError('Use a concise 75–145 word story')
        owners={};given=False;visible={'hero'}
        for shot in self.shots:
            verbs={e.verb for e in shot.events};text=shot.text.lower()
            if shot.delivery and re.sub(r'[^a-z0-9]','',shot.delivery.lower())!=re.sub(r'[^a-z0-9]','',text):
                raise ValueError('Voice delivery may alter punctuation and pauses, never the words')
            for pattern,required in [(r'\b(ran|run|running|raced|sprinted)\b',{'run'}),(r'\b(grabbed|lifted)\b',{'pick_up'}),(r'\b(offered|handed|gave)\b',{'give'}),(r'\b(dropped|fell)\b',{'drop'}),(r'\b(stepped|walked|hurried)\b',{'walk','run'}),(r'\b(hid|hide|skidded behind)\b',{'hide'})]:
                if re.search(pattern,text) and not verbs.intersection(required):raise ValueError('Narration describes an action absent from its scene events')
            if re.search(r'\b(flew|flying|swam|sliced|cut|drove|exploded)\b',text):raise ValueError('Narration requests a motion not supported by this asset library')
            if 'rain' in text and shot.environment!='alley':raise ValueError('Rain narration requires a rain-enabled set')
            for event in shot.events:
                if event.verb=='reveal' and (event.actor=='visitor' or event.target=='visitor'):visible.add('visitor')
                if event.verb=='pick_up':owners[event.target]=event.actor
                if event.verb in ('give','drop'):
                    if owners.get(event.target)!=event.actor:raise ValueError('Cannot give/drop an object before picking it up')
                    if event.verb=='give' and 'visitor' not in visible:raise ValueError('Reveal the recipient before a visible handover')
                    owners[event.target]='visitor' if event.verb=='give' else None
                    given|=event.verb=='give'
        if not given:raise ValueError('The supported story arc needs a visible object handover')
        if self.brand!='Curiosity Rendered':raise ValueError('Instagram story branding must be Curiosity Rendered')
        return self

class StoryRequest(Strict):
    seed:int=Field(default_factory=lambda:secrets.randbelow(2**31),ge=0,le=2**31-1)
    style:Literal['auto','cinematic','storybook','noir']='auto'
    motif:Literal['auto','shadow_chase','unexpected_guest']='auto'
    setting:Literal['auto','bakery','garden']='auto'
    visitor:Literal['auto','mouse','bird']='auto'
    prize:Literal['auto','cake','pie','bread']='auto'

def plan_story(request:StoryRequest,previous=()):
    """Select an exciting, animatable premise by motion, twist and novelty scores."""
    rng=random.Random(request.seed)
    candidates=[{'motif':'shadow_chase','title':'The Midnight Cake Monster','motion':5,'twist':5},
                {'motif':'unexpected_guest','title':'The Smallest Birthday Guest','motion':3,'twist':4}]
    for c in candidates:c['score']=c['motion']+c['twist']-(8 if c['motif'] in previous else 0)
    chosen=max(candidates,key=lambda c:c['score']) if request.motif=='auto' else next(c for c in candidates if c['motif']==request.motif)
    name=rng.choice(['Milo','Nori','Finn','Arlo'])
    visitor=rng.choice(['mouse','bird']) if request.visitor=='auto' else request.visitor
    prize=rng.choice(['cake','pie','bread']) if request.prize=='auto' else request.prize
    setting=rng.choice(['bakery','garden']) if request.setting=='auto' else request.setting
    style=rng.choice(['cinematic','storybook','noir']) if request.style=='auto' else request.style
    def e(verb,actor='hero',target='prize',mood='neutral',to=(0,0,0)):
        return dict(verb=verb,actor=actor,target=target,mood=mood,to=to)
    shots=[]
    def beat(text,env,camera,*events,shadow=False,suspense=False,pause=.2):
        shots.append(dict(text=text,environment=env,camera=camera,events=list(events),shadow=shadow,suspense=suspense,pause=pause))
    if chosen['motif']=='shadow_chase':
        beat(f'At midnight, a monster reached for {name}\'s last {prize}.',setting,'low',e('look',mood='afraid'),shadow=True,suspense=True)
        beat('He grabbed it... and ran!',setting,'tracking',e('pick_up'),e('run',mood='afraid',to=(2,0,0)),shadow=True)
        beat('Past the '+('ovens' if setting=='bakery' else 'garden walls')+'. Straight into the rain.', 'alley','tracking',e('run',mood='afraid',to=(-2,0,0)))
        beat('But that enormous shadow followed him.', 'alley','wide',e('look',mood='afraid'),shadow=True,suspense=True)
        beat('He skidded behind a wall. A dead end.', 'alley','over_shoulder',e('hide',mood='afraid',to=(1,0,0)),shadow=True)
        beat('He raised a rolling pin. The monster raised its claws.', 'alley','close',e('pick_up',target='tool',mood='angry'),e('gesture',target='tool',mood='angry'),shadow=True,suspense=True)
    else:
        beat(f'Someone was stealing the last {prize}. Or so {name} thought.',setting,'close',e('look',mood='surprised'),shadow=True,suspense=True)
        beat('He grabbed it and hurried outside.',setting,'tracking',e('pick_up'),e('walk',to=(2,0,0)),shadow=True)
        beat('He raced after it through the rain.','alley','low',e('run',to=(-2,0,0)))
        beat('He followed it into a narrow alley.','alley','tracking',e('walk',to=(1,0,0)))
        beat('There was nowhere left to hide.','alley','wide',e('hide',mood='afraid'),shadow=True)
        beat('He lifted a rolling pin. Just in case.','alley','close',e('pick_up',target='tool'),e('gesture',target='tool',mood='angry'),shadow=True)
    beat('Then... a tiny '+('squeak.' if visitor=='mouse' else 'chirp.'),'alley','insert',e('reveal',actor='visitor',mood='curious'),pause=.45)
    beat(f'A {visitor} stepped into the light.', 'alley','low',e('walk',actor='visitor',to=(-.65,-.6,0)),e('look',mood='surprised'))
    beat('It had brought a birthday candle. Not a weapon.', 'alley','insert',e('reveal',actor='visitor',target='candle',mood='happy'))
    beat(f'{name} offered the {prize}. Problem solved?', 'alley','over_shoulder',e('give',mood='happy'),pause=.35)
    beat(f'The {visitor} shook its head... and whistled.', 'alley','close',e('gesture',actor='visitor',mood='happy'),pause=.5)
    beat('The entire family poured out of the shadows!', 'alley','wide',e('crowd',actor='visitor',mood='happy'),e('look',mood='surprised'))
    beat('The real monster? The guest list.', 'alley','close',e('celebrate',mood='surprised'),pause=.7)
    return StoryPlan(title=chosen['title'].replace('Cake',prize.title()),premise=f'An original suspense-comedy: {name} mistakes a tiny birthday visitor\'s shadow for a monster. The handover reveals an unexpectedly large party.',motif=chosen['motif'],style=style,seed=request.seed,prize=prize,
        characters={'hero':Character(kind='human',name=name,color=rng.choice(['#335e79','#875134','#426456'])), 'visitor':Character(kind=visitor,name='Pip',color='#776a81')},shots=shots)

def as_spec(plan):
    return {'channel_id':'curiosity-rendered','topic':plan.title,'format':'short','content_type':'fiction','visual':'story_animation',
        'story_plan':plan.model_dump(),'script':' '.join(s.text for s in plan.shots),'sources':[],'facts':[],'use_local_ai':False,'generated_music':True,
        'research_evidence':'Original fictional story compiled from a validated event grammar, with object ownership continuity and licensed reusable rig; not a factual claim.',
        'disclosure':'Original fictional animation with generated environments and synthetic narration. Snow Rig © Blender Foundation | studio.blender.org, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/). Character animation and scene adaptation by Curiosity Rendered.'}
