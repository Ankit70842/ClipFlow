from typing import Literal
from fastapi import APIRouter,Query,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from backend.discovery.config import DiscoveryConfig
from backend.discovery.permissions import PermissionChange


class ProviderChange(BaseModel):
    model_config=ConfigDict(extra='forbid')
    enabled: bool
    interval_seconds: int=Field(default=1800,ge=300,le=86400)
    local_folder: str | None=Field(default=None,max_length=240)


def discovery_router(engine):
    router=APIRouter(prefix='/api/discovery')

    @router.get('/status')
    def status():
        return engine.status()

    @router.get('/settings')
    def settings():
        return engine.config().model_dump()

    @router.post('/settings')
    def configure(config:DiscoveryConfig):
        return engine.configure(config)

    @router.post('/providers/{provider_id}')
    def provider(provider_id:str,change:ProviderChange):
        return engine.configure_provider(provider_id,**change.model_dump())

    @router.post('/now')
    def now(provider:Literal['synthetic','local','submissions','twitch','youtube','kick'] | None=None):
        return {'jobs':engine.discover_now(provider)}

    @router.get('/clips')
    def clips(limit:int=Query(50,ge=1,le=200),offset:int=Query(0,ge=0),search:str=Query('',max_length=200),
              category:str=Query('',max_length=40),language:str=Query('',max_length=12),rights:str=Query('',max_length=30),
              provider:str=Query('',max_length=40),selection:str=Query('',max_length=40)):
        return engine.clips(limit,offset,search,category,language,rights,provider,selection)

    @router.get('/creators')
    def creators(limit:int=Query(50,ge=1,le=200),offset:int=Query(0,ge=0),search:str=Query('',max_length=200),
                 category:str=Query('',max_length=40),language:str=Query('',max_length=12),rights:str=Query('',max_length=30)):
        return engine.creators(limit,offset,search,category,language,rights)

    @router.post('/permissions/{streamer_id}')
    def permissions(streamer_id:str,change:PermissionChange):
        return engine.permissions.update(streamer_id,change)

    @router.get('/outreach')
    def outreach():
        return engine.permissions.outreach()

    @router.get('/candidates')
    def candidates():
        return engine.candidates()

    @router.post('/select')
    def select():
        from backend.discovery.selection import select_candidates
        if engine.queue.state()['state']!='running':
            raise HTTPException(409,'Start or resume automation before selecting candidates')
        engine.permissions.reconcile()
        return {'selected':select_candidates(engine.db,engine.config(),engine.clock)}

    return router
