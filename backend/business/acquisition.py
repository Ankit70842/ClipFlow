import hashlib
import json
from pathlib import Path
import shutil
import time
from uuid import uuid4
from pydantic import BaseModel,ConfigDict,Field
from backend.generation.campaigns import MEDIA
from backend.generation.media import probe
from backend.providers.local import LocalMediaProvider,safe_root
from backend.discovery.store import ingest_page
from backend.discovery.permissions import PermissionChange
from backend.pipeline.rights import RightsGate


class SourceRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    opportunity_id: str=Field(max_length=80)
    filename: str=Field(min_length=1,max_length=240)
    evidence: str=Field(min_length=20,max_length=2000)
    commercial_reuse: bool
    commentary_allowed: bool=False
    campaign_provided_or_explicitly_licensed: bool
    category: str=Field(default='entertainment',max_length=40)
    language: str=Field(default='en',pattern=r'^[a-z]{2,3}$')


class Acquisition:
    def __init__(self,business,discovery): self.business,self.discovery=business,discovery

    def prepare(self,body):
        suffix=Path(body.filename).suffix.lower()
        if suffix not in LocalMediaProvider.extensions: raise ValueError('Choose MP4, MOV, MKV or WebM footage')
        if not body.commercial_reuse or not body.campaign_provided_or_explicitly_licensed: raise ValueError('Only campaign-provided or explicitly licensed commercial footage can be imported')
        with self.business.db.connect() as conn:
            _,o=self.business._op(conn,body.opportunity_id)
            if not o.terms_confirmed or not o.terms_evidence or o.generation_allowed is not True: raise ValueError('Confirm the campaign brief and permission for local editing first')
            if o.generation_template and o.generation_template.commentary and not body.commentary_allowed: raise ValueError('This template requires commentary permission')
            if conn.execute('SELECT count(*) FROM media_acquisitions').fetchone()[0]>=500: raise ValueError('Source import record cap reached')
            aid=str(uuid4());folder=MEDIA/'acquired'/aid;folder.mkdir(parents=True)
            path=folder/('source'+suffix)
            conn.execute('INSERT INTO media_acquisitions VALUES(?,?,?,?,?,?,?,?,?)',(aid,body.opportunity_id,Path(body.filename).name,str(path.relative_to(MEDIA)),'',body.evidence,time.time(),'pending',body.model_dump_json()))
        return {'id':aid,'upload_url':'/api/business/sources/'+aid+'/file','maximum_bytes':512*1024**2,'note':'Import the file obtained through the authorized marketplace/source owner workflow. No remote URL fetching occurs.'}

    async def receive(self,aid,request):
        with self.business.db.connect() as conn:
            row=conn.execute('SELECT * FROM media_acquisitions WHERE id=?',(aid,)).fetchone()
            claimed=conn.execute("UPDATE media_acquisitions SET status='receiving' WHERE id=? AND status='pending'",(aid,)).rowcount
        if not row or row['status']!='pending': raise ValueError('Source import is missing or already uploaded')
        if not claimed: raise ValueError('Source import is already receiving a file')
        path=(MEDIA/row['path']);safe_root(path.parent,MEDIA)
        part=path.with_suffix('.part');total=0;digest=hashlib.sha256()
        free_limit=self.business.settings().minimum_free_mb*1024**2
        try:
            with part.open('xb') as stream:
                async for chunk in request.stream():
                    total+=len(chunk)
                    if total>512*1024**2 or shutil.disk_usage(path.parent).free-len(chunk)<free_limit: raise ValueError('Source exceeds 512 MB import limit or free storage reserve')
                    stream.write(chunk);digest.update(chunk)
            if not total: raise ValueError('Source file was empty')
            info=probe(part)
            if not info['audio'] or not info['width'] or not 20<=info['duration']<=7200: raise ValueError('Source must contain readable video/audio and last 20 seconds to 120 minutes')
            part.replace(path)
            metadata=json.loads(row['config_json'])
            path.with_suffix(path.suffix+'.clipflow.json').write_text(json.dumps({'creator':'Authorized source '+aid,'title':Path(row['original_name']).stem[:200],
                'duration':info['duration'],'published_at':time.time(),'category':metadata['category'],'language':metadata['language'],'timestamp_basis':'local authorized acquisition time, not an asserted original publication date'}),encoding='utf-8')
            with self.business.db.connect() as conn: conn.execute("UPDATE media_acquisitions SET status='awaiting_discovery',content_hash=? WHERE id=?",(digest.hexdigest(),aid))
        except Exception:
            with self.business.db.connect() as conn: conn.execute("UPDATE media_acquisitions SET status='pending' WHERE id=?",(aid,))
            raise
        finally: part.unlink(missing_ok=True)
        return {'stored':True,'status':'awaiting_discovery','next':'Start automation to ingest, apply the documented source grant and map the clip to this campaign'}

    def recover(self):
        with self.business.db.connect() as conn:
            rows=conn.execute("SELECT * FROM media_acquisitions WHERE status='receiving'").fetchall()
            for row in rows:
                path=MEDIA/row['path'];safe_root(path.parent,MEDIA)
                path.with_suffix('.part').unlink(missing_ok=True)
                conn.execute("UPDATE media_acquisitions SET status='pending' WHERE id=?",(row['id'],))

    def retry(self,aid):
        with self.business.db.connect() as conn:
            changed=conn.execute("UPDATE media_acquisitions SET status='awaiting_discovery' WHERE id=? AND status='review_required'",(aid,)).rowcount
            if not changed: raise ValueError('Only an import requiring review can be retried')
        return {'retry_queued':True}

    def tick(self):
        if self.business.queue.state()['state']!='running': return
        with self.business.db.connect() as conn: rows=conn.execute("SELECT * FROM media_acquisitions WHERE status='awaiting_discovery' ORDER BY created_at LIMIT 2").fetchall()
        for row in rows:
            path=MEDIA/row['path'];body=SourceRequest.model_validate_json(row['config_json'])
            try:
                provider=LocalMediaProvider(path.parent,allowed_root=MEDIA,db=self.business.db,guard=lambda:self.business.queue.state()['state']=='running')
                page=provider.clips(limit=10)
                if len(page.items)!=1 or page.items[0].content_hash!=row['content_hash']: raise ValueError('Imported source file changed; import it as a new authorized asset')
                ingest_page(self.business.db,'local',page.items,self.discovery.config(),time.time(),lambda:self.business.queue.state()['state']=='running')
                with self.business.db.connect() as conn:
                    clip=conn.execute('SELECT * FROM source_clips WHERE content_hash=?',(row['content_hash'],)).fetchone()
                    if not clip: continue
                    creator=conn.execute('SELECT display_name FROM streamers WHERE id=?',(clip['streamer_id'],)).fetchone()[0]
                if creator=='Authorized source '+row['id']:
                    with self.business.db.connect() as conn: _,campaign=self.business._op(conn,row['opportunity_id'])
                    if not campaign.deadline: raise ValueError('Campaign/source license deadline must be confirmed before rights are applied')
                    self.discovery.permissions.update(clip['streamer_id'],PermissionChange(status='authorized',evidence=body.evidence,platforms=['youtube'],commercial_reuse=True,commentary_allowed=body.commentary_allowed,expires_at=campaign.deadline))
                else: RightsGate(self.business.db).require_commercial_permission(clip['id'],body.commentary_allowed,'youtube')
                with self.business.db.connect() as conn: _,o=self.business._op(conn,row['opportunity_id'])
                self.business.save(o.model_copy(update={'authorized_clip_ids':list(dict.fromkeys([*o.authorized_clip_ids,clip['id']])),'rights_evidence':o.rights_evidence or body.evidence}))
                with self.business.db.connect() as conn: conn.execute("UPDATE media_acquisitions SET status='ready' WHERE id=?",(row['id'],))
            except Exception as error:
                with self.business.db.connect() as conn:
                    conn.execute("UPDATE media_acquisitions SET status='review_required' WHERE id=?",(row['id'],))
                    self.business.action(conn,'campaign_review','Source import needs review: '+type(error).__name__,'acquisition:'+row['id'],row['opportunity_id'])
