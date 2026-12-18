from datetime import datetime,timezone
import json
import time
from uuid import uuid4
from pydantic import BaseModel,ConfigDict,Field,model_validator
from typing import Literal
from backend.workers.queue import timestamp

STATUSES=('unknown','permission_required','permission_requested','authorized','denied','expired','revoked')


class PermissionChange(BaseModel):
    model_config=ConfigDict(extra='forbid')
    status: Literal['unknown','permission_required','permission_requested','authorized','denied','expired','revoked']
    evidence: str=Field(default='',max_length=4000)
    platforms: list[Literal['youtube','instagram']]=Field(default_factory=list,max_length=2)
    commercial_reuse: bool=False
    commentary_allowed: bool=False
    restrictions: str=Field(default='',max_length=2000)
    attribution: str=Field(default='',max_length=1000)
    expires_at: datetime | None=None

    @model_validator(mode='after')
    def documented(self):
        if self.status=='authorized' and not (self.evidence.strip() and self.platforms and self.commercial_reuse):
            raise ValueError('Authorization requires evidence, permitted platforms and commercial reuse permission')
        if self.expires_at and self.expires_at.tzinfo is None:
            raise ValueError('Permission expiry must include a timezone')
        return self


def commentary_required(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='campaigns'").fetchone():
        return True
    campaign=conn.execute('SELECT config_json FROM campaigns WHERE active=1').fetchone()
    return json.loads(campaign[0]).get('commentary',True) if campaign else True


def rights_eligible(conn,streamer_id,now,platform=None):
    row=conn.execute('''SELECT r.*,p.commercial_reuse,p.commentary_allowed,p.expires_at,p.revoked_at,p.evidence
        FROM creator_rights r LEFT JOIN content_permissions p ON p.id=r.permission_id AND p.streamer_id=r.streamer_id
        WHERE r.streamer_id=?''',(streamer_id,)).fetchone()
    if not row or row['status']!='authorized':
        return False
    if not (row['commercial_reuse'] and (row['commentary_allowed'] or not commentary_required(conn)) and row['evidence'] and row['evidence'].strip()) or row['revoked_at'] or row['restrictions'].strip():
        return False
    platforms=[platform] if platform else ['youtube']
    if platform is None and conn.execute("SELECT 1 FROM sqlite_master WHERE name='business_opportunities'").fetchone():
        campaign=conn.execute('SELECT o.config_json FROM business_opportunities o JOIN campaigns c ON c.id=o.generation_campaign_id WHERE c.active=1').fetchone()
        if campaign: platforms=json.loads(campaign[0])['platforms']
    if not platforms or any(p not in json.loads(row['platforms_json']) for p in platforms):
        return False
    if row['expires_at']:
        try:
            expiry=datetime.fromisoformat(row['expires_at'])
            if expiry.tzinfo is None or expiry.timestamp()<=now:
                return False
        except ValueError:
            return False
    return True


class Permissions:
    def __init__(self,db,clock=time.time):
        self.db,self.clock=db,clock

    def update(self,streamer_id,change: PermissionChange):
        now=timestamp()
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            if not conn.execute('SELECT 1 FROM streamers WHERE id=?',(streamer_id,)).fetchone():
                raise KeyError(streamer_id)
            permission_id=None
            if change.status=='authorized':
                if change.expires_at and change.expires_at.timestamp()<=self.clock():
                    raise ValueError('Authorization expiry must be in the future')
                prior=conn.execute('SELECT id FROM content_permissions WHERE streamer_id=? AND evidence=?',(streamer_id,change.evidence.strip())).fetchone()
                if not prior and conn.execute('SELECT count(*) FROM content_permissions WHERE streamer_id=?',(streamer_id,)).fetchone()[0]>=100:
                    raise ValueError('Permission history limit reached; archive evidence before adding more')
                permission_id=prior['id'] if prior else str(uuid4())
                expires=change.expires_at.astimezone(timezone.utc).isoformat() if change.expires_at else None
                conn.execute('''INSERT INTO content_permissions VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                    commercial_reuse=excluded.commercial_reuse,commentary_allowed=excluded.commentary_allowed,expires_at=excluded.expires_at,revoked_at=NULL,updated_at=excluded.updated_at''',
                    (permission_id,streamer_id,change.evidence.strip(),int(change.commercial_reuse),int(change.commentary_allowed),expires,None,now,now))
            else:
                previous=conn.execute('SELECT permission_id FROM creator_rights WHERE streamer_id=?',(streamer_id,)).fetchone()
                permission_id=previous['permission_id'] if previous else None
                if permission_id:
                    conn.execute('UPDATE content_permissions SET revoked_at=?,updated_at=? WHERE id=?',(now,now,permission_id))
            conn.execute('''INSERT INTO creator_rights VALUES(?,?,?,?,?,?,?) ON CONFLICT(streamer_id) DO UPDATE SET
                permission_id=excluded.permission_id,status=excluded.status,platforms_json=excluded.platforms_json,
                restrictions=excluded.restrictions,attribution=excluded.attribution,updated_at=excluded.updated_at''',
                (streamer_id,permission_id,change.status,json.dumps(change.platforms),change.restrictions,change.attribution,now))
            conn.execute('UPDATE source_clips SET permission_id=?,updated_at=? WHERE streamer_id=?',(permission_id,now,streamer_id))
            self._block_invalid(conn)
            conn.execute('INSERT INTO discovery_events VALUES(?,?,?,?,?)',(str(uuid4()),None,'permission_changed',json.dumps({'streamer_id':streamer_id,'status':change.status}),self.clock()))
            conn.execute('DELETE FROM discovery_events WHERE id IN (SELECT id FROM discovery_events ORDER BY created_at DESC LIMIT -1 OFFSET 2000)')
            conn.commit()
        return {'streamer_id':streamer_id,'status':change.status}

    def _block_invalid(self,conn):
        rows=conn.execute("SELECT t.id,t.clip_id,c.streamer_id FROM candidate_tasks t JOIN source_clips c ON c.id=t.clip_id WHERE t.status='queued'").fetchall()
        for row in rows:
            if not rights_eligible(conn,row['streamer_id'],self.clock()):
                conn.execute("UPDATE candidate_tasks SET status='blocked',reason='Permission no longer eligible',updated_at=? WHERE id=?",(timestamp(),row['id']))
                conn.execute("UPDATE discovered_metadata SET selection_status='rights_blocked' WHERE clip_id=?",(row['clip_id'],))

    def reconcile(self):
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            for row in conn.execute("SELECT r.streamer_id,p.expires_at FROM creator_rights r JOIN content_permissions p ON p.id=r.permission_id WHERE r.status='authorized'").fetchall():
                if row['expires_at']:
                    try:
                        expiry=datetime.fromisoformat(row['expires_at'])
                        expired=expiry.tzinfo is None or expiry.timestamp()<=self.clock()
                    except ValueError:
                        expired=True
                    if expired:
                        conn.execute("UPDATE creator_rights SET status='expired',updated_at=? WHERE streamer_id=?",(timestamp(),row['streamer_id']))
            self._block_invalid(conn)
            conn.commit()

    def outreach(self,limit=100):
        self.reconcile()
        with self.db.connect() as conn:
            rows=conn.execute('''SELECT s.id,s.display_name,p.category,p.provenance,r.status FROM streamers s
                JOIN creator_profiles p ON p.streamer_id=s.id JOIN creator_rights r ON r.streamer_id=s.id
                WHERE r.status IN('unknown','permission_required','permission_requested') ORDER BY p.creator_score DESC LIMIT ?''',(limit,)).fetchall()
        return [dict(r)|{'draft':f"Hello {r['display_name']}, I would like to request documented commercial permission to create short-form videos with substantive original commentary from your footage. Please confirm permitted source material, YouTube/Instagram use, attribution, restrictions, and expiry. I will not use or publish footage without your written authorization.",'sent':False} for r in rows]
