from datetime import datetime
from decimal import Decimal
from typing import Literal
from fastapi import APIRouter,Request,HTTPException
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
import json
import csv
import io
import shutil
import zipfile
from uuid import uuid4
from backend.generation.campaigns import MEDIA,ROOT
from backend.business.acquisition import SourceRequest
from pydantic import BaseModel,ConfigDict,Field
from backend.business.models import Opportunity,Account,Settings
from backend.business.intelligence import extract_brief
from backend.business.credentials import OAuthPreparation
from backend.business.publishing import YouTubeContract,InstagramContract
from backend.workers.queue import timestamp


class Body(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)

class Brief(Body):
    text: str=Field(max_length=15000)

class Review(Body):
    opportunity_id: str=Field(max_length=80)
    video_id: str=Field(max_length=80)
    evidence: str=Field(min_length=1,max_length=3000)

class Schedule(Body):
    opportunity_id: str=Field(max_length=80)
    video_id: str=Field(max_length=80)
    account_id: str=Field(max_length=80)
    due_at: datetime | None=None

class Complete(Body):
    published_url: str | None=Field(default=None,max_length=2000)
    submission_ref: str | None=Field(default=None,max_length=300)
    evidence: str=Field(default='',max_length=3000)

class Metrics(Body):
    qualifying_views: int=Field(ge=0,le=10**12)
    pool_total_views: int | None=Field(default=None,ge=0,le=10**15)
    evidence: str=Field(min_length=1,max_length=3000)
    external_ref: str=Field(min_length=1,max_length=300)

class Ledger(Body):
    kind: Literal['approved','received','fee','processing_cost']
    amount: Decimal=Field(ge=0,max_digits=14,decimal_places=4)
    currency: str=Field(pattern=r'^[A-Z]{3}$')
    evidence: str=Field(min_length=1,max_length=3000)
    external_ref: str=Field(min_length=1,max_length=300)

class Reject(Body):
    evidence: str=Field(min_length=1,max_length=3000)

class OAuth(Body):
    platform: Literal['youtube','instagram']
    client_id: str=Field(min_length=1,max_length=300)
    redirect_uri: str=Field(max_length=2000)

class OAuthState(Body):
    state: str=Field(max_length=200)
    platform: Literal['youtube','instagram']
    redirect_uri: str=Field(max_length=2000)


def business_router(b,acquisition=None):
    router=APIRouter(prefix='/api/business')

    @router.get('/catalog')
    def catalog(): return b.catalog()

    @router.post('/extract')
    def extract(body:Brief): return extract_brief(body.text)

    @router.get('/opportunities')
    def opportunities(): return b.opportunities()

    @router.post('/opportunities')
    def save(body:Opportunity): return b.save(body)

    @router.get('/accounts')
    def accounts():
        with b.db.connect() as conn:
            return [dict(r) for r in conn.execute('SELECT id,platform,label,status,mode,country,evidence FROM business_accounts')]

    @router.post('/accounts')
    def account(body:Account): return b.save_account(body)

    @router.get('/settings')
    def settings(): return b.settings()

    @router.post('/settings')
    def settings_save(body:Settings):
        with b.db.connect() as conn: conn.execute('UPDATE business_settings SET config_json=? WHERE id=1',(body.model_dump_json(),))
        return body

    @router.post('/review')
    def review(body:Review): return b.review(body.opportunity_id,body.video_id,body.evidence)

    @router.post('/schedule')
    def schedule(body:Schedule):
        if body.due_at and not body.due_at.tzinfo: raise ValueError('Schedule must include timezone')
        return b.schedule(body.opportunity_id,body.video_id,body.account_id,body.due_at.timestamp() if body.due_at else None)

    @router.get('/actions')
    def actions(): return b.actions()

    @router.get('/submission-batch')
    def batch(include_videos:bool=False):
        actions=b.actions()['actions'];manifest=[];files={}
        for a in actions:
            entry={k:a.get(k) for k in ('title','kind','instruction','deadline','target_url','published_url','simulation','estimated_potential')}
            entry['metadata']=a.get('metadata');entry['video_url']='/api/generation/videos/'+a['video_id']+'/video' if a.get('video_id') else None
            if a.get('video_id') and a.get('opportunity_id'):
                with b.db.connect() as conn:
                    try: _,_,v,_=b.verify_video(conn,a['opportunity_id'],a['video_id'],False)
                    except (ValueError,PermissionError): entry['file_excluded']='Campaign/rights validation failed; resolve the action first'
                    else: files[v['id']]=ROOT/v['media_path']
            manifest.append(entry)
        chosen=list(files.items())[:5] if include_videos else []
        size=sum(p.stat().st_size for _,p in chosen)
        if size>500*1024**2 or shutil.disk_usage(b.db.path.parent).free-size<b.settings().minimum_free_mb*1024**2: raise HTTPException(409,'Batch exceeds 500 MB or free-space reserve; download videos individually')
        folder=MEDIA/'temp'/'submission-batches';folder.mkdir(parents=True,exist_ok=True)
        path=folder/(str(uuid4())+'.zip')
        try:
            with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_STORED) as archive:
                archive.writestr('submission-manifest.json',json.dumps({'actions':manifest,'included_videos':[v for v,_ in chosen],
                    'note':'Manual preparation only. Verify native sound, disclosures and campaign acceptance. No marketplace request is made.'},indent=2))
                output=io.StringIO();writer=csv.writer(output);writer.writerow(['Campaign','Action','Deadline','Official link','Published URL','Title','Description'])
                for a in manifest:
                    cells=[a.get('title'),a.get('kind'),a.get('deadline'),a.get('target_url'),a.get('published_url'),(a.get('metadata') or {}).get('title'),(a.get('metadata') or {}).get('description')]
                    writer.writerow([("'"+str(v)) if str(v or '').lstrip().startswith(('=','+','-','@')) or str(v or '').startswith(('\t','\r')) else v for v in cells])
                archive.writestr('submission-checklist.csv',output.getvalue())
                for vid,video in chosen: archive.write(video,vid+'.mp4')
        except Exception:
            path.unlink(missing_ok=True);raise
        return FileResponse(path,media_type='application/zip',filename='ClipFlow-submission-batch.zip',background=BackgroundTask(path.unlink,missing_ok=True))

    @router.post('/sources')
    def source(body:SourceRequest): return acquisition.prepare(body)

    @router.put('/sources/{aid}/file')
    async def source_file(aid:str,request:Request): return await acquisition.receive(aid,request)

    @router.get('/sources')
    def sources():
        with b.db.connect() as conn: return [dict(r) for r in conn.execute('SELECT id,opportunity_id,original_name,content_hash,status,created_at FROM media_acquisitions ORDER BY created_at DESC LIMIT 100')]

    @router.post('/sources/{aid}/retry')
    def retry_source(aid:str): return acquisition.retry(aid)

    @router.post('/actions/{aid}/complete')
    def complete(aid:str,body:Complete): return b.complete(aid,**body.model_dump())

    @router.get('/earnings')
    def earnings(): return b.earnings()

    @router.post('/deliveries/{did}/metrics')
    def metrics(did:str,body:Metrics): return b.metrics(did,body.qualifying_views,body.pool_total_views,body.evidence,body.external_ref)

    @router.post('/deliveries/{did}/ledger')
    def ledger(did:str,body:Ledger): return b.ledger(did,body.kind,body.amount,body.currency,body.evidence,body.external_ref)

    @router.post('/deliveries/{did}/reject')
    def reject(did:str,body:Reject):
        with b.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            d=conn.execute('SELECT status FROM business_deliveries WHERE id=?',(did,)).fetchone()
            if not d: raise KeyError(did)
            if d[0] not in ('pending_approval','simulated_submitted'): raise ValueError('Only a pending submission can be rejected')
            conn.execute("UPDATE business_deliveries SET status='rejected',rejection_reason=?,updated_at=? WHERE id=?",(body.evidence,timestamp(),did))
            b.event(conn,'submission_rejected',{'id':did,'evidence':body.evidence});conn.commit()
        return {'rejected':True}

    @router.get('/setup')
    def setup():
        return {'live_publishing_enabled':False,'credentials_required_now':False,
            'steps':[
                'Choose ONE campaign marketplace, confirm its current brief, India payout method and any identity/tax requirements. Do not register for all services.',
                'Use ONE eligible YouTube channel or Instagram professional account. Record campaign-specific new-account and audience-country eligibility.',
                'Confirm licensed footage/assets, sponsored-content disclosures, native sound requirements, and caption/commentary compliance.',
                'Use Action Required for manual upload, published URL and marketplace submission. No API credentials needed for this path.'],
            'future_api':{
                'youtube':{'accounts':['Google account with YouTube channel','Google Cloud project with YouTube Data API enabled and Desktop OAuth client'],
                    'scopes':[YouTubeContract.scope],'blockers':['OAuth consent/testing or verification, upload audit/private-only restrictions and current quota must be checked before enabling live transport'], 'docs':YouTubeContract.docs},
                'instagram':{'accounts':['Instagram professional business/creator account','Meta developer app configured for Instagram Login'],
                    'scopes':InstagramContract.scopes,'blockers':['Registered HTTPS OAuth callback','Approved permissions and valid Instagram token','Public HTTPS media hosting; local dashboard URLs cannot be fetched by Meta'],
                    'note':'This Instagram Login route does not universally require a Facebook Page.','docs':InstagramContract.docs}},
            'credentials':'Open YouTube for implemented Desktop OAuth, encrypted refresh tokens, resumable private uploads and analytics. Public operation requires a verified private test and explicit initial approval. Instagram remains manual.'}

    @router.post('/oauth/prepare')
    def oauth(body:OAuth): return OAuthPreparation(b.db).prepare(**body.model_dump())

    @router.post('/oauth/validate-state')
    def state(body:OAuthState): return OAuthPreparation(b.db).consume(**body.model_dump())

    return router
