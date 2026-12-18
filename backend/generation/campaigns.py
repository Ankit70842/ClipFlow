from pathlib import Path
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field,model_validator

ROOT=Path(__file__).resolve().parents[2]
MEDIA=ROOT/'media'


class Campaign(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    name: str=Field(min_length=1,max_length=100)
    brief: str=Field(default='',max_length=2000)
    layout: Literal['auto','blur','crop','split']='auto'
    facecam: tuple[float,float,float,float] | None=None
    min_duration: float=Field(default=20,ge=20,le=60)
    max_duration: float=Field(default=35,ge=20,le=60)
    commentary: bool=True
    narration: bool=False
    captions: bool=True
    require_speech: bool=True
    language: str=Field(default='en',pattern=r'^[a-z]{2,3}$')
    watermark: str=Field(default='',max_length=100)
    logo: str | None=None
    logo_evidence: str=Field(default='',max_length=1000)
    music: str | None=None
    music_evidence: str=Field(default='',max_length=1000)
    music_volume: float=Field(default=.12,ge=0,le=.5)
    hashtags: list[str]=Field(default_factory=list,max_length=20)
    attribution: str=Field(default='',max_length=500)
    disclosure: str=Field(default='',max_length=500)
    font_size: int=Field(default=64,ge=36,le=90)
    max_source_minutes: int=Field(default=30,ge=1,le=120)

    @model_validator(mode='after')
    def valid(self):
        if self.max_duration<self.min_duration:
            raise ValueError('Maximum duration must be at least the minimum')
        if self.narration and not self.commentary:
            raise ValueError('Narration cannot be enabled when commentary is prohibited')
        for name,evidence in (('logo',self.logo_evidence),('music',self.music_evidence)):
            if getattr(self,name):
                if not evidence.strip():
                    raise ValueError(f'{name} requires documented usage permission')
                asset_path(getattr(self,name),{'.png','.jpg','.jpeg'} if name=='logo' else {'.wav','.mp3','.m4a','.ogg'})
        if any(not tag.lstrip('#').replace('_','').isalnum() or len(tag)>60 for tag in self.hashtags):
            raise ValueError('Hashtags must contain letters, numbers or underscores')
        if self.facecam:
            x,y,w,h=self.facecam
            if not (0<=x<1 and 0<=y<1 and 0<w<=1 and 0<h<=1 and x+w<=1 and y+h<=1):
                raise ValueError('Facecam rectangle must fit the frame using normalized coordinates')
        return self


def asset_path(relative,extensions=None):
    root=MEDIA.resolve()
    path=(root/relative).resolve()
    if not path.is_relative_to(root) or not path.is_file() or any(p.is_symlink() or (hasattr(p,'is_junction') and p.is_junction()) for p in (MEDIA/relative,*(MEDIA/relative).parents) if p.is_relative_to(MEDIA)):
        raise ValueError('Asset must be a regular file inside media/')
    if extensions and path.suffix.lower() not in extensions:
        raise ValueError('Unsupported campaign asset format')
    return path
