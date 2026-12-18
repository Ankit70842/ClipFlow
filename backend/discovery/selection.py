from datetime import datetime,timezone
import shutil
from uuid import uuid4
from collections import deque
from backend.discovery.permissions import rights_eligible
from backend.workers.queue import timestamp


def select_candidates(db,config,clock,guard=lambda:True):
    if not guard():
        return 0
    now=clock()
    day=datetime.fromtimestamp(now,timezone.utc).date().isoformat()
    selected=0
    with db.connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        if conn.execute('SELECT state FROM automation_settings').fetchone()[0]!='running':
            return 0
        today=conn.execute('''SELECT t.*,c.streamer_id,m.category FROM candidate_tasks t JOIN source_clips c ON c.id=t.clip_id
            JOIN discovered_metadata m ON m.clip_id=t.clip_id WHERE t.selected_day=?''',(day,)).fetchall()
        creator_counts={}
        category_counts={}
        for task in today:
            creator_counts[task['streamer_id']]=creator_counts.get(task['streamer_id'],0)+1
            category_counts[task['category']]=category_counts.get(task['category'],0)+1
        used=conn.execute("SELECT coalesce(sum(reserved_bytes),0),coalesce(sum(processing_seconds),0) FROM candidate_tasks WHERE status IN('queued','processed')").fetchone()
        storage,seconds=used[0],used[1]
        capacity=min(config.storage_budget_mb*1024**2,max(0,shutil.disk_usage(db.path.parent).free-config.min_free_mb*1024**2))
        rows=conn.execute('''SELECT m.*,c.streamer_id FROM discovered_metadata m JOIN source_clips c ON c.id=m.clip_id
            WHERE NOT EXISTS(SELECT 1 FROM candidate_tasks t WHERE t.clip_id=m.clip_id)
            AND NOT EXISTS(SELECT 1 FROM generated_videos v WHERE v.source_clip_id=m.clip_id)
            ORDER BY m.score DESC,m.clip_id LIMIT 50000''').fetchall()
        # Round-robin category pools keep diversity while preserving descending score within each category.
        pools={}
        for row in rows:
            pools.setdefault(row['category'],deque()).append(row)
        ordered=[]
        while any(pools.values()):
            for category in sorted(pools,key=lambda k:-(pools[k][0]['score'] if pools[k] else -1)):
                if pools[category]:
                    ordered.append(pools[category].popleft())
        authorized=set()
        current=conn.execute("SELECT o.config_json FROM business_opportunities o JOIN campaigns c ON c.id=o.generation_campaign_id WHERE c.active=1 AND o.state='eligible'").fetchone()
        if current:
            from backend.business.models import Opportunity
            from backend.business.service import Business
            from backend.workers.queue import Queue
            opportunity=Opportunity.model_validate_json(current[0])
            if opportunity.auto_generate and not Business(db,Queue(db),clock).gate(opportunity): authorized=set(opportunity.authorized_clip_ids)
        for row in ordered:
            reason=None
            from backend.production import enabled
            if enabled(conn) and row['provenance'] in ('synthetic','validation'): continue
            if row['category'] not in config.categories or (config.languages and row['language'] not in config.languages):
                reason='preference_filtered'
            elif not row['available']:
                reason='unavailable'
            elif row['published_at'] is None or row['duration'] is None:
                reason='metadata_incomplete'
            elif row['score']<config.min_score and row['clip_id'] not in authorized:
                reason='below_threshold'
            elif row['published_at'] is not None and now-row['published_at']>config.max_age_hours*3600:
                reason='stale'
            elif row['saturation']>=config.max_saturation:
                reason='saturated'
            elif not rights_eligible(conn,row['streamer_id'],now):
                reason='rights_blocked'
            elif len(today)+selected>=config.daily_limit:
                reason='daily_limit'
            elif creator_counts.get(row['streamer_id'],0)>=config.per_creator:
                reason='creator_limit'
            elif category_counts.get(row['category'],0)>=config.per_category:
                reason='category_limit'
            reserve=max(row['file_size'],50*1024**2)
            cost=max(row['duration'] or 60,30)*2
            if reason is None and (storage+reserve>capacity or seconds+cost>config.processing_budget_seconds):
                reason='resource_budget'
            if reason:
                conn.execute('UPDATE discovered_metadata SET selection_status=? WHERE clip_id=?',(reason,row['clip_id']))
                continue
            # Guard check inside the write transaction prevents a stale pre-selection decision.
            if not guard():
                break
            now_text=timestamp()
            conn.execute('INSERT INTO candidate_tasks VALUES(?,?,?,?,?,?,?,?,?,?)',
                (str(uuid4()),row['clip_id'],'queued','synthetic' if row['provenance']=='synthetic' else 'real',
                 'Synthetic discovery metadata has no source media' if row['provenance']=='synthetic' else 'Awaiting active campaign render; publishing disabled',reserve,cost,day,now_text,now_text))
            conn.execute("UPDATE discovered_metadata SET selection_status='queued' WHERE clip_id=?",(row['clip_id'],))
            creator_counts[row['streamer_id']]=creator_counts.get(row['streamer_id'],0)+1
            category_counts[row['category']]=category_counts.get(row['category'],0)+1
            storage+=reserve
            seconds+=cost
            selected+=1
        conn.commit()
    return selected
