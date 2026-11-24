"""Idempotent bounded metadata persistence, separated from provider transport."""
import json
from uuid import uuid4,uuid5,NAMESPACE_URL
from backend.discovery.identity import identities
from backend.discovery.scoring import score_clip,creator_score
from backend.workers.queue import timestamp


def ingest_page(db,provider_id,items,config,now,guard):
    discovered=duplicates=0
    with db.connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        if conn.execute('SELECT state FROM automation_settings').fetchone()[0]!='running' or not guard():
            return 0,0
        for clip in items:
            keys,url,fingerprint=identities(provider_id,clip)
            found=conn.execute('SELECT clip_id FROM duplicate_identities WHERE identity IN ('+','.join('?' for _ in keys)+')',keys).fetchall()
            if len({r['clip_id'] for r in found})>1:
                # Conflicting aliases are quarantined, never silently merged.
                duplicates+=1
                continue
            existing=found[0]['clip_id'] if found else None
            if not existing:
                legacy=conn.execute('SELECT id FROM source_clips WHERE (platform=? AND external_id=?) OR (content_hash IS NOT NULL AND content_hash=?)',
                    (provider_id,clip.external_id,clip.content_hash)).fetchone()
                existing=legacy['id'] if legacy else None
            if existing:
                duplicates+=1
                conn.execute('UPDATE discovered_metadata SET duplicate_count=duplicate_count+1 WHERE clip_id=?',(existing,))
            else:
                if conn.execute('SELECT count(*) FROM source_clips').fetchone()[0]>=config.max_records:
                    continue
                if conn.execute('SELECT count(*) FROM streamers').fetchone()[0]>=10000:
                    continue
            if conn.execute('SELECT count(*) FROM duplicate_identities').fetchone()[0]+len(keys)>150000:
                continue
            sid=str(uuid5(NAMESPACE_URL,f'clipflow:{provider_id}:{clip.creator.external_id}'))
            if not conn.execute('SELECT 1 FROM streamers WHERE platform=? AND external_id=?',(provider_id,clip.creator.external_id)).fetchone() and conn.execute('SELECT count(*) FROM streamers').fetchone()[0]>=10000:
                continue
            created=timestamp()
            c=clip.creator
            conn.execute('''INSERT INTO streamers VALUES(?,?,?,?,?,?) ON CONFLICT(platform,external_id) DO UPDATE SET
                display_name=excluded.display_name,updated_at=excluded.updated_at''',
                (sid,provider_id,c.external_id,c.name,created,created))
            # A pre-existing Step 1 streamer may use another UUID.
            sid=conn.execute('SELECT id FROM streamers WHERE platform=? AND external_id=?',(provider_id,c.external_id)).fetchone()[0]
            conn.execute('''INSERT INTO creator_profiles VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(streamer_id) DO UPDATE SET
                category=excluded.category,language=excluded.language,audience=excluded.audience,last_active=excluded.last_active,
                frequency=excluded.frequency,growth=excluded.growth,suitability=excluded.suitability,creator_score=excluded.creator_score,updated_at=excluded.updated_at''',
                (sid,provider_id,c.category,c.language,c.audience,c.last_active,c.frequency,c.growth,c.suitability,
                 creator_score(c,now,1 if c.category in config.categories else 0),c.provenance,created))
            conn.execute("INSERT OR IGNORE INTO creator_rights(streamer_id,status,updated_at) VALUES(?,'unknown',?)",(sid,created))
            # These are original, fictional metadata fixtures, never inferred real creator permissions.
            if provider_id=='synthetic' and int(c.external_id.rsplit('-',1)[-1])%3==0:
                permission=str(uuid5(NAMESPACE_URL,'synthetic-permission:'+sid))
                conn.execute('INSERT OR IGNORE INTO content_permissions VALUES(?,?,?,?,?,?,?,?,?)',
                    (permission,sid,'ClipFlow original synthetic metadata fixture only; no real footage or creator consent asserted',1,1,None,None,created,created))
                conn.execute('''UPDATE creator_rights SET status='authorized',permission_id=?,platforms_json='["youtube","instagram"]'
                    WHERE streamer_id=? AND status='unknown' AND permission_id IS NULL''',(permission,sid))
            rights=conn.execute('SELECT permission_id FROM creator_rights WHERE streamer_id=?',(sid,)).fetchone()
            clip_id=existing or str(uuid4())
            if not existing:
                conn.execute('INSERT INTO source_clips VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                    (clip_id,sid,rights['permission_id'],provider_id,clip.external_id,clip.title,url,clip.content_hash,int(clip.provenance=='synthetic'),created,created))
                discovered+=1
            for identity in keys:
                conn.execute('''INSERT INTO duplicate_identities VALUES(?,?,?,?,1) ON CONFLICT(identity) DO UPDATE SET
                    last_seen=excluded.last_seen,sightings=sightings+1''',(identity,clip_id,now,now))
            prior=conn.execute('SELECT * FROM discovered_metadata WHERE clip_id=?',(clip_id,)).fetchone()
            if prior and prior['provider_id']!=provider_id:
                continue  # Never combine engagement counters from different platforms.
            age=max(0,(now-clip.published_at)/3600) if clip.published_at is not None else None
            baseline_views=prior['previous_views'] if prior else clip.views
            baseline_time=prior['previous_observed'] if prior else now
            observed=baseline_views is not None and clip.views is not None and baseline_time is not None and now-baseline_time>=60
            velocity=max(0,clip.views-baseline_views)/((now-baseline_time)/3600) if observed else (clip.views/max(age,1) if clip.views is not None and age is not None else None)
            if observed:
                baseline_views,baseline_time=clip.views,now
            quality=sum(v is not None for v in (clip.published_at,clip.duration,clip.views,c.audience))/4
            recent=conn.execute('''SELECT count(*) FROM candidate_tasks t JOIN source_clips s ON s.id=t.clip_id
                WHERE s.streamer_id=? AND t.status='processed' ''',(sid,)).fetchone()[0]
            saturation=min(1,recent/10)
            result=score_clip(views=clip.views,age_hours=age,velocity=velocity,likes=clip.likes,comments=clip.comments,
                audience=c.audience,duration=clip.duration,category_relevance=1 if c.category in config.categories else 0,
                reliability=clip.reliability,metadata_quality=quality,saturation=saturation,weights=config.weights)
            result['velocity_basis']='observed delta' if observed else ('lifetime average proxy' if velocity is not None else 'unavailable')
            conn.execute('''INSERT INTO discovered_metadata(clip_id,provider_id,canonical_url,fingerprint,duration,published_at,
                views,likes,comments,previous_views,previous_observed,observed_at,velocity,category,language,reliability,
                provenance,local_path,file_size,available,saturation,score,explanation_json,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(clip_id) DO UPDATE SET
                duration=excluded.duration,published_at=excluded.published_at,views=excluded.views,likes=excluded.likes,comments=excluded.comments,
                previous_views=excluded.previous_views,previous_observed=excluded.previous_observed,observed_at=excluded.observed_at,
                velocity=excluded.velocity,category=excluded.category,language=excluded.language,reliability=excluded.reliability,
                local_path=excluded.local_path,file_size=excluded.file_size,available=excluded.available,saturation=excluded.saturation,
                score=excluded.score,explanation_json=excluded.explanation_json,updated_at=excluded.updated_at''',
                (clip_id,provider_id,url,fingerprint,clip.duration,clip.published_at,clip.views,clip.likes,clip.comments,baseline_views,baseline_time,
                 now,velocity,c.category,c.language,clip.reliability,clip.provenance,clip.local_path,clip.file_size,int(clip.available),saturation,result['score'],json.dumps(result),created))
            conn.execute('UPDATE source_clips SET title=?,updated_at=? WHERE id=?',(clip.title,created,clip_id))
            conn.execute('UPDATE creator_profiles SET creator_score=? WHERE streamer_id=?',
                (creator_score(c,now,1 if c.category in config.categories else 0,result['score']/100),sid))
        conn.commit()
    return discovered,duplicates
