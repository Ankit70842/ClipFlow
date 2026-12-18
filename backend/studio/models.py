from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)


class Source(Strict):
    url: str=Field(max_length=1500)
    excerpt: str=Field(min_length=25,max_length=1200)


class Fact(Strict):
    claim: str=Field(min_length=10,max_length=700)
    sources: list[int]=Field(min_length=2,max_length=5)


class OriginalSpec(Strict):
    channel_id: str='scene-decoded'
    topic: str=Field(min_length=5,max_length=160)
    format: Literal['short','long']='short'
    content_type: Literal['factual','fiction']='factual'
    sources: list[Source]=Field(default_factory=list,max_length=8)
    facts: list[Fact]=Field(default_factory=list,max_length=12)
    script: str=Field(default='',max_length=14000)
    research_evidence: str=Field(min_length=20,max_length=2000)
    use_local_ai: bool=True
    visual: Literal['motion_graphics','frame_rate_demo','cinematic_keeper','story_animation']='motion_graphics'
    story_plan: dict | None=None
    strategy_ref: str | None=Field(default=None,max_length=80)
    strategy_applied: list[Literal['story_format','target_seconds','writer_temperature','beat_pause']]=Field(default_factory=list,max_length=4)
    music: str | None=None
    music_evidence: str=Field(default='',max_length=1200)
    generated_music: bool=False
    footage: str | None=None
    footage_evidence: str=Field(default='',max_length=2000)
    disclosure: str='Original animation with local AI assistance and synthetic narration.'
    @model_validator(mode='after')
    def source_indices(self):
        if self.content_type=='factual' and (len(self.sources)<2 or len(self.facts)<2):
            raise ValueError('Factual videos need at least two facts and two sources')
        if self.content_type=='fiction':
            if self.visual=='story_animation':
                from backend.studio.story_engine import StoryPlan
                plan=StoryPlan.model_validate(self.story_plan)
                if self.script!=' '.join(s.text for s in plan.shots) or self.topic!=plan.title or self.format!='short' or self.sources or self.facts or self.use_local_ai or self.music or self.footage:
                    raise ValueError('Fiction narration must match its validated event graph; no unverified factual claims or campaign assets')
                if 'fiction' not in self.disclosure.lower() or 'Snow Rig' not in self.disclosure:
                    raise ValueError('Fiction and licensed rig attribution must be disclosed')
                return self
            from backend.studio.cinematic import example
            preset=example()
            if self.visual!='cinematic_keeper' or self.script!=preset['script'] or self.topic!=preset['topic'] or self.format!='short' or self.use_local_ai or self.sources or self.facts or self.music or self.footage:
                raise ValueError('Fiction currently requires the authored cinematic keeper preset and its matching script, without factual claims or external assets')
            if 'fiction' not in self.disclosure.lower():raise ValueError('Fiction must be disclosed')
        elif self.visual in ('cinematic_keeper','story_animation'):raise ValueError('These animated story scenes are fiction, not factual evidence')
        if self.story_plan is not None:raise ValueError('Story plans require story_animation')
        for f in self.facts:
            if len(set(f.sources))<2 or any(i<0 or i>=len(self.sources) for i in f.sources):
                raise ValueError('Each fact must reference at least two different source records')
        if self.music and len(self.music_evidence.strip())<20: raise ValueError('Music needs a commercial-use license record')
        if self.music and self.generated_music: raise ValueError('Choose licensed music or generated original tones, not both')
        if self.footage and len(self.footage_evidence.strip())<20: raise ValueError('Footage needs an explicit commercial-use license record')
        for path in (self.music,self.footage):
            if path and (not path.replace('\\','/').startswith('licensed/') or '..' in path.replace('\\','/').split('/')):
                raise ValueError('Original external assets must be in media/licensed; campaign/acquired footage cannot be relabelled as owned content')
        return self


class Niche(Strict):
    id: str=Field(pattern=r'^[a-z0-9-]{3,50}$')
    name: str=Field(min_length=3,max_length=80)
    niche: str=Field(min_length=5,max_length=300)
    keywords: list[str]=Field(default_factory=list,max_length=20)
    auto_generate: bool=False
    interval_hours: int=Field(default=12,ge=12,le=168)


class Idea(Strict):
    kind: Literal['web_app','calculator','windows_utility','extension','digital_product','small_game','affiliate','existing_software']
    title: str=Field(min_length=5,max_length=180)
    demand_evidence: str=Field(min_length=20,max_length=3000)
    source_urls: list[str]=Field(min_length=1,max_length=8)
    actual_earnings_paise: int | None=Field(default=None,ge=0)
    production_cost_paise: int=Field(default=0,ge=0)
    manual_minutes: int=Field(default=30,ge=0,le=10000)
    demand_score: float=Field(ge=0,le=1)
    affiliate_disclosure: str=''
    @model_validator(mode='after')
    def affiliate(self):
        if self.kind=='affiliate' and not self.affiliate_disclosure.strip():
            raise ValueError('Affiliate promotion requires a clear disclosure and program permission review')
        return self
