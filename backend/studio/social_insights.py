import json,time
from datetime import datetime,timedelta,timezone
from backend.studio.publishing import metric
from backend.studio.social_auth import graph

def values(result):
    out={}
    for r in result.get('data',[]):
        v=r.get('values',[])
        out[r.get('name')]=v[-1].get('value') if v else r.get('total_value',{}).get('value')
    return out

def collect(social,cid):
    connection,token=social.credentials(cid);social.ensure_destination(connection,token)
    with social.db.connect() as c:rows=c.execute("SELECT * FROM social_outbox WHERE connection_id=? AND status='published' ORDER BY created_at DESC LIMIT 20",(cid,)).fetchall()
    if not rows:return {'available':False,'reason':'No live-published posts; no metrics simulated'}
    platform=connection['platform'];auth={'Authorization':'Bearer '+token};reports=[]
    for row in rows:
        data=json.loads(row['data_json']);raw={};meta={};flat={};watch=None;average=None;curve=None
        if platform=='instagram':
            meta=social.http.request('GET',graph(connection)+'/'+row['external_id'],headers=auth,params={'fields':'id,like_count,comments_count,timestamp,permalink'})
            metrics='views,reach,saved,shares,total_interactions'
            raw=social.http.request('GET',graph(connection)+'/'+row['external_id']+'/insights',headers=auth,params={'metric':metrics});flat=values(raw)
        elif platform=='facebook':
            if row['format']=='reel':
                raw=social.http.request('GET',graph(connection)+'/'+row['external_id']+'/video_insights',headers=auth,params={'metric':'total_video_views,total_video_avg_time_watched,total_video_view_total_time,total_video_retention_graph_autoplayed','period':'lifetime'});flat=values(raw)
                watch=flat.get('total_video_view_total_time');watch=watch/1000 if isinstance(watch,(int,float)) else None
                average=flat.get('total_video_avg_time_watched');average=average/1000 if isinstance(average,(int,float)) else None;curve=flat.get('total_video_retention_graph_autoplayed')
            else:meta=social.http.request('GET',graph(connection)+'/'+row['external_id'],headers=auth,params={'fields':'id,shares,reactions.summary(true),comments.summary(true)'})
        elif platform=='pinterest':
            end=datetime.now(timezone.utc).date();start=end-timedelta(days=28)
            raw=social.http.request('GET','https://api.pinterest.com/v5/pins/'+row['external_id']+'/analytics',headers=auth,params={'start_date':str(start),'end_date':str(end),'metric_types':'IMPRESSION,PIN_CLICK,OUTBOUND_CLICK,SAVE,VIDEO_MRC_VIEW,VIDEO_AVG_WATCH_TIME'})
            flat=raw.get('all',{}).get('summary_metrics',{})
        else:return {'available':False,'reason':'Telegram configuration deferred; no view analytics adapter'}
        normal={'views':flat.get('views',flat.get('total_video_views',flat.get('VIDEO_MRC_VIEW'))),'likes':meta.get('like_count'),
                'comments':meta.get('comments_count'),'shares':flat.get('shares'),'saves':flat.get('saved',flat.get('SAVE')),
                'watch_time_seconds':watch,'average_watch_time_seconds':average,'retention_curve':curve,
                'estimated_revenue':None,'revenue_currency':None,'published_at':data.get('published_at'),
                'raw':{'metadata':meta,'insights':raw},'note':'Unknown/unsupported metrics and revenue stay unknown; view definitions differ by platform.'}
        if meta.get('timestamp'):normal['published_at']=datetime.fromisoformat(meta['timestamp'].replace('Z','+00:00')).timestamp()
        metric(social.db,platform,cid,row['external_id'],normal)
        data['analytics']={'captured_at':time.time(),'data':normal}
        with social.db.connect() as c:c.execute('UPDATE social_outbox SET data_json=? WHERE id=?',(json.dumps(data),row['id']))
        reports.append(normal)
    return {'available':True,'reports':reports}

def due(social):
    now=time.time()
    with social.db.connect() as c:
        rows=c.execute("SELECT DISTINCT a.id FROM social_connections a JOIN social_outbox s ON s.connection_id=a.id WHERE a.status='identity_verified' AND s.status='published' AND a.platform!='telegram'").fetchall()
    for row in rows:
        key='social-measurements:'+row['id']
        with social.db.connect() as c:
            last=c.execute('SELECT next_run FROM studio_runs WHERE key=?',(key,)).fetchone()
            if last and last[0]>now:continue
            c.execute("INSERT INTO studio_runs VALUES(?,?,'{}') ON CONFLICT(key) DO UPDATE SET next_run=excluded.next_run",(key,now+24*3600))
        try:
            collect(social,row['id'])
            with social.db.connect() as c:c.execute('UPDATE studio_runs SET next_run=? WHERE key=?',(now+6*3600,key))
        except Exception:social.studio.action('social-insights:'+row['id'],'Official insights unavailable; check access/scopes. Missing views, retention and income remain unknown. Next automatic read is deferred for a day.')
        return
