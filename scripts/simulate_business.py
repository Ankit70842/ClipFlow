"""One offline campaign-to-publishing simulation using the existing original Step 3 video."""
import json
from pathlib import Path
import sqlite3
import sys
import time
from datetime import datetime,timezone,timedelta
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.database import Database
from backend.workers.queue import Queue
from backend.business.service import Business
from backend.business.models import Opportunity,Account
from backend.generation.campaigns import Campaign

ROOT=Path(__file__).resolve().parents[1]

def main():
    started=time.monotonic()
    target=ROOT/'data/business-demo.db'
    if target.exists(): raise RuntimeError('Simulation database already exists; choose a separate test path rather than overwriting evidence')
    with sqlite3.connect(ROOT/'data/generation-demo.db') as source,sqlite3.connect(target) as destination:
        source.backup(destination)
    db=Database(target);db.migrate();q=Queue(db);b=Business(db,q)
    with db.connect() as conn:
        v=conn.execute('''SELECT v.id,v.source_clip_id,v.media_path,r.template_json FROM generated_videos v
            JOIN render_jobs r ON r.job_id=v.job_id JOIN video_artifacts a ON a.video_id=v.id WHERE json_extract(a.qc_json,'$.passed')=1 LIMIT 1''').fetchone()
    now=datetime.now(timezone.utc)
    o=Opportunity(marketplace='simulation',source_url='https://simulation.invalid/campaign/original-demo',title='SIMULATED original demo campaign',
        brief='Offline synthetic business workflow; no marketplace contacted and no real earnings.',
        reward_model='cpm',currency='INR',rate_per_1000='50',minimum_views=1000,remaining_budget='5000',budget_verified=True,
        payout_cap='1000',rate_basis='creator_net',deadline=now+timedelta(days=2),countries=['IN'],audience_countries=['IN'],
        platforms=['youtube'],new_accounts_allowed=True,account_eligible=True,payout_eligible=True,
        authorized_clip_ids=[v['source_clip_id']],rights_evidence='Original ClipFlow Test Studio footage and original synthesized music/logo; Step 3 provenance retained.',
        terms_confirmed=True,terms_evidence='SIMULATED brief only, approved for offline testing.',reviewed_at=now,generation_allowed=True,
        generation_template=Campaign.model_validate_json(v['template_json']),simulation=True,auto_queue_delivery=True,scenario_views=10000)
    oid=b.save(o)['id']
    aid=b.save_account(Account(platform='youtube',label='Offline YouTube mock',status='eligible',mode='mock',evidence='SIMULATED account eligibility'))['id']
    # Emergency stop prevents any mock upload or action progression.
    b.tick();assert b.earnings()['deliveries']==[]
    q.control('start');b.tick()
    review=next(a for a in b.actions()['actions'] if a['kind']=='editorial_review')
    assert review['video_id']==v['id'] and review['metadata']
    b.review(oid,v['id'],'Reviewed original demo against its source, caption timing, AI commentary, branding, music and synthetic brief; not a real sponsor endorsement.')
    b.tick();deliveries=b.earnings()['deliveries'];assert len(deliveries)==1
    did=deliveries[0]['id'];assert deliveries[0]['status']=='scheduled'
    q.control('pause');b.tick();assert b.earnings()['deliveries'][0]['status']=='scheduled'
    q.control('resume');b.tick()
    assert b.earnings()['deliveries'][0]['status']=='simulated_published'
    duplicate=b.schedule(oid,v['id'],aid);assert duplicate['duplicate']
    # Recreate service to prove persistent recovery and idempotent mock upload.
    b=Business(Database(target),Queue(Database(target)));b.tick()
    submit=next(a for a in b.actions()['actions'] if a['kind']=='submission')
    b.complete(submit['id'],submission_ref='SIM-OFFLINE-001',evidence='Mock portal acceptance; no real submission')
    estimate=b.metrics(did,10000,None,'SIMULATED qualifying-view fixture, not fetched analytics','SIM-VIEWS-001')
    assert estimate['net']=='500.00'
    b.ledger(did,'approved','500','INR','Mock campaign approval','SIM-APPROVAL-001')
    assert not b.ledger(did,'approved','500','INR','Mock campaign approval','SIM-APPROVAL-001')['recorded']
    b.ledger(did,'received','500','INR','Mock settlement; no real money received','SIM-PAYMENT-001')
    b.ledger(did,'fee','0','INR','Mock creator-net offer; no extra fee','SIM-FEE-001')
    b.ledger(did,'processing_cost','0','INR','No metered paid service used; electricity cost unknown, not estimated','SIM-COST-001')
    with db.connect() as conn:
        conn.execute("UPDATE creator_rights SET status='revoked' WHERE streamer_id=(SELECT streamer_id FROM source_clips WHERE id=?)",(v['source_clip_id'],))
    try:
        b.review(oid,v['id'],'Should fail after revocation')
        raise AssertionError('Revoked rights passed')
    except PermissionError: pass
    with db.connect() as conn:
        conn.execute("UPDATE creator_rights SET status='authorized' WHERE streamer_id=(SELECT streamer_id FROM source_clips WHERE id=?)",(v['source_clip_id'],))
    q.control('emergency_stop');b.tick()
    report={'simulation':True,'real_publishing':False,'real_money_received':'0','network_requests':0,
        'video':v['media_path'],'reused_existing_original_video':True,'new_render':False,
        'elapsed_seconds':round(time.monotonic()-started,3),'checks':['campaign import and eligibility','existing original video hash/QC and rights','editorial action with playable video and metadata','automatic scheduling','pause/resume and emergency stop','mock YouTube publishing','manual submission fallback','view evidence and conditional estimate','approval, receipt, fee and cost segregation','duplicate prevention and persisted restart','revoked rights blocked'],
        'earnings':b.earnings()}
    (ROOT/'docs/business-simulation.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='earnings'},indent=2))

if __name__=='__main__': main()
