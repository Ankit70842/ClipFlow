from datetime import datetime
from decimal import Decimal
from typing import Literal
from urllib.parse import urlsplit
import ipaddress
from pydantic import BaseModel,ConfigDict,Field,field_validator,model_validator
from backend.generation.campaigns import Campaign


def public_url(value):
    u=urlsplit(value)
    host=(u.hostname or '').lower()
    if u.scheme!='https' or not host or u.username or u.password or u.port not in (None,443) or host in ('localhost','127.0.0.1') or host.endswith(('.local','.internal')):
        raise ValueError('Use a public HTTPS URL without credentials')
    try:
        address=ipaddress.ip_address(host)
    except ValueError:
        address=None
    if address and not address.is_global:
        raise ValueError('Private network URLs are not supported')
    return value


class Opportunity(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    marketplace: str=Field(min_length=1,max_length=50)
    source_url: str=Field(max_length=2000)
    title: str=Field(min_length=1,max_length=120)
    brief: str=Field(default='',max_length=15000)
    revenue_stream: Literal['paid_clipping','music_promotion','logo_placement','hashtag_campaign','platform_monetization','affiliate']='paid_clipping'
    reward_model: Literal['cpm','fixed','pool','retainer','unknown']='unknown'
    currency: str=Field(default='INR',pattern=r'^[A-Z]{3}$')
    rate_per_1000: Decimal | None=Field(default=None,ge=0,max_digits=14,decimal_places=4)
    fixed_reward: Decimal | None=Field(default=None,ge=0,max_digits=14,decimal_places=4)
    reward_pool: Decimal | None=Field(default=None,ge=0,max_digits=14,decimal_places=4)
    remaining_budget: Decimal | None=Field(default=None,ge=0,max_digits=14,decimal_places=4)
    budget_verified: bool=False
    minimum_views: int | None=Field(default=None,ge=0,le=10**12)
    payout_cap: Decimal | None=Field(default=None,ge=0,max_digits=14,decimal_places=4)
    fee_percent: Decimal | None=Field(default=None,ge=0,le=100,max_digits=7,decimal_places=4)
    rate_basis: Literal['gross','creator_net','unknown']='unknown'
    deadline: datetime | None=None
    countries: list[str]=Field(default_factory=list,max_length=100)
    audience_countries: list[str]=Field(default_factory=list,max_length=100)
    platforms: list[Literal['youtube','instagram']]=Field(default_factory=list,max_length=2)
    new_accounts_allowed: bool | None=None
    account_eligible: bool | None=None
    payout_eligible: bool | None=None
    authorized_clip_ids: list[str]=Field(default_factory=list,max_length=200)
    rights_evidence: str=Field(default='',max_length=3000)
    terms_confirmed: bool=False
    participation_accepted: bool | None=None
    campaign_available: bool | None=None
    availability_evidence: str=Field(default='',max_length=3000)
    max_submissions: int | None=Field(default=None,ge=1,le=10000)
    terms_evidence: str=Field(default='',max_length=3000)
    reviewed_at: datetime | None=None
    generation_allowed: bool | None=None
    generation_template: Campaign | None=None
    required_hashtags: list[str]=Field(default_factory=list,max_length=20)
    required_attribution: str=Field(default='',max_length=500)
    required_disclosure: str=Field(default='',max_length=500)
    required_logo: bool=False
    required_music: bool=False
    editing_requirements: str=Field(default='',max_length=3000)
    account_requirements: str=Field(default='',max_length=2000)
    submission_requirements: str=Field(default='',max_length=2000)
    approval_requirements: str=Field(default='',max_length=2000)
    submission_url: str | None=Field(default=None,max_length=2000)
    competition_count: int | None=Field(default=None,ge=0,le=10**9)
    manual_minutes: float | None=Field(default=None,ge=0,le=10000)
    estimated_processing_seconds: float | None=Field(default=None,ge=0,le=100000)
    scenario_views: int | None=Field(default=None,ge=0,le=10**12)
    sponsor: str=Field(default='',max_length=120)
    exclusive: bool=True
    simulation: bool=False
    auto_generate: bool=False
    auto_queue_delivery: bool=False

    @field_validator('source_url','submission_url')
    @classmethod
    def url(cls,value):
        return public_url(value) if value else value

    @model_validator(mode='after')
    def dates(self):
        if any(d is not None and d.tzinfo is None for d in (self.deadline,self.reviewed_at)):
            raise ValueError('Dates must include a timezone')
        return self


class Settings(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    country: str=Field(default='IN',pattern=r'^[A-Z]{2}$')
    audience_country: str=Field(default='IN',pattern=r'^[A-Z]{2}$')
    daily_publish_limit: int=Field(default=3,ge=0,le=50)
    daily_generation_limit: int=Field(default=3,ge=0,le=50)
    max_daily_processing_seconds: int=Field(default=1800,ge=0,le=86400)
    minimum_free_mb: int=Field(default=1024,ge=0,le=102400)
    terms_max_age_hours: int=Field(default=24,ge=1,le=168)
    batch_hour_local: int=Field(default=18,ge=0,le=23)
    notifications_enabled: bool=False
    live_publishing_enabled: Literal[False]=False


class Account(BaseModel):
    model_config=ConfigDict(extra='forbid')
    platform: Literal['youtube','instagram']
    label: str=Field(min_length=1,max_length=100)
    status: Literal['unknown','eligible','ineligible','revoked']='unknown'
    mode: Literal['manual','mock']='manual'
    country: str=Field(default='IN',pattern=r'^[A-Z]{2}$')
    evidence: str=Field(default='',max_length=2000)

    @model_validator(mode='after')
    def eligible_evidence(self):
        if self.status=='eligible' and not self.evidence.strip():
            raise ValueError('Eligible accounts need recorded eligibility evidence')
        return self
