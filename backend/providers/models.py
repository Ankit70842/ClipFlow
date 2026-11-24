"""Normalized metadata contracts. Missing measurements remain None, never invented."""
from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar, Literal
from pydantic import BaseModel, ConfigDict, Field

CATEGORIES=('gaming','funny moments','reactions','esports','entertainment')
T=TypeVar('T')


class Creator(BaseModel):
    model_config=ConfigDict(frozen=True,extra='forbid',allow_inf_nan=False)
    external_id: str=Field(min_length=1,max_length=160)
    name: str=Field(min_length=1,max_length=200)
    category: str='entertainment'
    language: str='und'
    audience: int | None=Field(default=None,ge=0)
    last_active: float | None=None
    frequency: float | None=Field(default=None,ge=0)
    growth: float | None=None
    suitability: float=Field(default=.5,ge=0,le=1)
    provenance: Literal['synthetic','local','submission','external']='external'


class Clip(BaseModel):
    model_config=ConfigDict(frozen=True,extra='forbid',allow_inf_nan=False)
    external_id: str=Field(min_length=1,max_length=160)
    creator: Creator
    title: str=Field(min_length=1,max_length=500)
    url: str | None=Field(default=None,max_length=2048)
    published_at: float | None=None
    duration: float | None=Field(default=None,gt=0,le=86400)
    views: int | None=Field(default=None,ge=0)
    likes: int | None=Field(default=None,ge=0)
    comments: int | None=Field(default=None,ge=0)
    reliability: float=Field(default=.8,ge=0,le=1)
    provenance: Literal['synthetic','local','submission','external']='external'
    content_hash: str | None=None
    local_path: str | None=None
    file_size: int=Field(default=0,ge=0)
    available: bool=True


@dataclass(frozen=True)
class Page(Generic[T]):
    items: tuple[T,...]
    next_cursor: str | None=None


class ProviderError(Exception):
    """Safe operator-facing provider error; never include request tokens/response bodies."""


class RateLimited(ProviderError):
    def __init__(self, retry_after=60):
        super().__init__('Provider rate limit reached')
        self.retry_after=max(1,min(86400,float(retry_after)))


class DiscoveryInterrupted(ProviderError):
    pass


class MetadataProvider(Protocol):
    id: str
    def creators(self,cursor: str | None=None,limit: int=100) -> Page[Creator]: ...
    def clips(self,cursor: str | None=None,limit: int=100) -> Page[Clip]: ...
    def creator(self,external_id: str) -> Creator | None: ...
    def recent_streams(self,external_id: str) -> tuple[dict,...]: ...
    def clip(self,external_id: str) -> Clip | None: ...
    def engagement(self,external_id: str) -> dict: ...
    def availability(self,external_id: str) -> bool: ...
    def authorization(self) -> dict: ...


class ProviderBase:
    id='base'
    def _lookup(self, method, external_id):
        cursor=None
        for _ in range(100):
            page=method(cursor,100)
            for item in page.items:
                if item.external_id==external_id:
                    return item
            if not page.next_cursor:
                return None
            cursor=page.next_cursor
        raise ProviderError('Provider lookup page limit reached')

    def creator(self,external_id):
        return self._lookup(self.creators,external_id)

    def clip(self,external_id):
        return self._lookup(self.clips,external_id)

    def engagement(self,external_id):
        item=self.clip(external_id)
        return {k:getattr(item,k) if item else None for k in ('views','likes','comments')}

    def availability(self,external_id):
        item=self.clip(external_id)
        return bool(item and item.available)

    def recent_streams(self,external_id):
        return ()  # No stream records supplied, not a claim that a creator has none.

    def authorization(self):
        return {'source_access':'offline','commercial_reuse':'unknown','live_tested':False}


def page_slice(items,cursor,limit):
    if not 1<=limit<=200:
        raise ProviderError('Page size must be between 1 and 200')
    try:
        start=int(cursor or 0)
        if start<0:
            raise ValueError
    except (ValueError,TypeError):
        raise ProviderError('Invalid pagination cursor') from None
    end=start+limit
    return Page(tuple(items[start:end]),str(end) if end<len(items) else None)
