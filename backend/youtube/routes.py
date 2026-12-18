from datetime import datetime
import json
from typing import Literal
from fastapi import APIRouter,Request,HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel,ConfigDict,Field
from backend.youtube.service import ACK
from backend.youtube.http import APIError


class Body(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)

class Connect(Body):
    scheduling_permission: bool=False
    channel_id:str='scene-decoded'
    monetary_analytics_permission:bool=False

class Audience(Body):
    mode:Literal['testing','personal','production']
    evidence:str=Field(min_length=30,max_length=2000)
    staged:bool=False

class Upload(Body):
    connection_id: str=Field(max_length=80)
    video_id: str=Field(max_length=80)
    opportunity_id: str | None=Field(default=None,max_length=80)
    review_evidence: str=Field(min_length=10,max_length=3000)
    made_for_kids: bool
    altered_media: bool
    paid_promotion: bool

class PublicApproval(Body):
    connection_id: str=Field(max_length=80)
    private_test_id: str=Field(max_length=80)
    evidence: str=Field(min_length=10,max_length=3000)
    quota_evidence: str=Field(min_length=10,max_length=3000)
    acknowledgement: str=Field(max_length=300)
    daily_limit: int=Field(default=1,ge=1,le=20)

class Schedule(Body):
    publish_at: datetime | None=None

class Resolve(Body):
    youtube_id: str | None=Field(default=None,max_length=11)
    confirmed_absent: bool=False
    evidence: str=Field(min_length=10,max_length=2000)

class Reapprove(Body):
    evidence: str=Field(min_length=10,max_length=2000)


def youtube_router(youtube):
    router=APIRouter()

    @router.get('/api/youtube/status')
    def status(): return youtube.status()

    @router.post('/api/youtube/client')
    async def client(request:Request):
        data=bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data)>32768: raise HTTPException(413,'Desktop OAuth JSON file must be under 32 KB')
        try: payload=json.loads(data)
        except (ValueError,UnicodeDecodeError): raise ValueError('Select the downloaded Desktop OAuth JSON file') from None
        return youtube.import_client(payload)

    @router.post('/api/youtube/connect')
    def connect(body:Connect): return youtube.start_oauth(body.scheduling_permission,body.channel_id,body.monetary_analytics_permission)

    @router.post('/api/youtube/audience')
    def audience(body:Audience):return youtube.declare_audience(body.mode,body.evidence,body.staged)

    @router.get('/oauth/callback')
    def callback(state:str='',code:str | None=None,error:str | None=None):
        if len(state)>200 or len(code or '')>4096 or len(error or '')>100: raise HTTPException(400,'Invalid OAuth response')
        try:
            youtube.callback(state,code,error)
        except (ValueError,APIError,OSError) as failure:
            youtube.notice('youtube-connect','YouTube connection needs attention',str(failure) if isinstance(failure,(ValueError,APIError)) else 'Windows credential storage failed')
        return RedirectResponse('/#YouTube',status_code=303)

    @router.post('/api/youtube/connections/{cid}/disconnect')
    def disconnect(cid:str): return youtube.disconnect(cid)

    @router.post('/api/youtube/connections/{cid}/check')
    def check(cid:str):
        return youtube.verify_destination(cid)

    @router.post('/api/youtube/publish/{uid}/automatic-time')
    def automatic_time(uid:str):
        from backend.studio.publishing import choose_time
        with youtube.db.connect() as c:r=c.execute('SELECT * FROM youtube_uploads WHERE id=?',(uid,)).fetchone()
        if not r:raise KeyError(uid)
        deadline=None
        if r['opportunity_id']:
            with youtube.db.connect() as c:_,campaign=youtube.business._op(c,r['opportunity_id']);deadline=campaign.deadline.timestamp()
        window=choose_time(youtube.db,'youtube:'+r['connection_id'],now=youtube.clock(),deadline=deadline,video_id=r['video_id'])
        youtube.request_public(uid,window['due_at'])
        return window|{'queued':True}

    @router.post('/api/youtube/uploads')
    def upload(body:Upload): return youtube.enqueue(body.connection_id,body.video_id,body.review_evidence,body.made_for_kids,body.altered_media,body.paid_promotion,body.opportunity_id)

    @router.post('/api/youtube/uploads/{uid}/{action}')
    def action(uid:str,action:Literal['cancel','retry']): return getattr(youtube,action)(uid)

    @router.post('/api/youtube/public-configuration')
    def approve(body:PublicApproval):
        return youtube.approve_public(body.connection_id,body.private_test_id,body.evidence,body.quota_evidence,body.acknowledgement,body.daily_limit)

    @router.post('/api/youtube/reconcile/{uid}')
    def reconcile(uid:str,body:Resolve): return youtube.resolve_uncertain(uid,body.youtube_id,body.confirmed_absent,body.evidence)

    @router.post('/api/youtube/reapprove/{uid}')
    def reapprove(uid:str,body:Reapprove): return youtube.reapprove(uid,body.evidence)

    @router.post('/api/youtube/public-disable')
    def disable():
        with youtube.db.connect() as conn:
            conn.execute('UPDATE youtube_policy SET public_enabled=0')
            conn.execute("UPDATE youtube_uploads SET status='private',publish_requested=0 WHERE status='publish_pending'")
        return {'public_enabled':False}

    @router.post('/api/youtube/publish/{uid}')
    def schedule(uid:str,body:Schedule):
        if body.publish_at and not body.publish_at.tzinfo: raise ValueError('Schedule needs an explicit timezone')
        return youtube.request_public(uid,body.publish_at.timestamp() if body.publish_at else None)

    @router.post('/api/youtube/analytics/{cid}')
    def analytics(cid:str): return youtube.analytics(cid)

    @router.get('/api/youtube/analytics')
    def reports():
        with youtube.db.connect() as conn:
            return [dict(r)|{'data':json.loads(r['data_json'])} for r in conn.execute('SELECT * FROM youtube_analytics ORDER BY fetched_at DESC LIMIT 100')]

    @router.get('/api/notices')
    def notices():
        with youtube.db.connect() as conn: return [dict(r) for r in conn.execute("SELECT * FROM intervention_notices WHERE status='open' ORDER BY created_at LIMIT 100")]

    return router
