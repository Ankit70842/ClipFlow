from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

Category=Literal['gaming','funny moments','reactions','esports','entertainment']
DEFAULT_WEIGHTS={'views':8,'velocity':24,'freshness':14,'engagement':12,'relative':10,'duration':8,'category':8,'reliability':6,'metadata':5,'novelty':5}


class DiscoveryConfig(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    categories: list[Category]=Field(default_factory=lambda:['gaming','funny moments','reactions','esports','entertainment'],min_length=1,max_length=5)
    languages: list[str]=Field(default_factory=list,max_length=10)
    min_score: float=Field(default=45,ge=0,le=100)
    daily_limit: int=Field(default=5,ge=0,le=100)
    per_creator: int=Field(default=1,ge=1,le=10)
    per_category: int=Field(default=2,ge=1,le=100)
    max_age_hours: int=Field(default=72,ge=1,le=720)
    max_saturation: float=Field(default=.8,ge=0,le=1)
    storage_budget_mb: int=Field(default=1024,ge=0,le=102400)
    processing_budget_seconds: int=Field(default=1800,ge=0,le=86400)
    min_free_mb: int=Field(default=1024,ge=0,le=102400)
    page_size: int=Field(default=100,ge=10,le=200)
    max_pages: int=Field(default=100,ge=1,le=100)
    max_records: int=Field(default=10000,ge=100,le=50000)
    weights: dict[str,float]=Field(default_factory=lambda:DEFAULT_WEIGHTS.copy())

    @model_validator(mode='after')
    def validate_weights(self):
        if set(self.weights)!=set(DEFAULT_WEIGHTS) or any(not 0<=v<=100 for v in self.weights.values()) or sum(self.weights.values())<=0:
            raise ValueError('Supply all ten nonnegative scoring weights with a positive total')
        if any(not s or len(s)>12 or not all(c.isalnum() or c=='-' for c in s) for s in self.languages):
            raise ValueError('Languages must be short language codes')
        return self
