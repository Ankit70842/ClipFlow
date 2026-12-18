"""Channel-scoped official reports. Missing/withheld measurements stay unknown."""
import json
from datetime import datetime,timezone,timedelta
from backend.youtube.http import APIError
from backend.studio.publishing import metric

def indexed(report):
    columns=[h['name'] for h in report.get('columnHeaders',[])]
    return {r[0]:dict(zip(columns,r)) for r in report.get('rows',[]) if r}

def collect(y,cid):
    connection=y.connection(cid);now=y.clock();end=datetime.fromtimestamp(now,timezone.utc).date();start=end-timedelta(days=28)
    params={'ids':'channel==MINE','startDate':str(start),'endDate':str(end),'dimensions':'video','maxResults':50}
    _,_,report=y.api(cid,'GET','https://youtubeanalytics.googleapis.com/v2/reports','analytics.reports',params=params|{'metrics':'views,engagedViews,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,comments,shares,subscribersGained'})
    reports=indexed(report)
    with y.db.connect() as c:
        uploads=c.execute('SELECT * FROM youtube_uploads WHERE connection_id=? AND youtube_id IS NOT NULL ORDER BY created_at DESC LIMIT 50',(cid,)).fetchall()
        existing={r['external_id']:json.loads(r['data_json']) for r in c.execute("SELECT * FROM publishing_metrics WHERE platform='youtube' AND connection_id=?",(cid,))}
    ids=list(dict.fromkeys([*reports,*[u['youtube_id'] for u in uploads]]))[:50];statistics={};money={}
    if ids:
        _,_,response=y.api(cid,'GET','https://www.googleapis.com/youtube/v3/videos','videos.list',params={'part':'snippet,statistics,status','id':','.join(ids)})
        statistics={r['id']:r for r in response.get('items',[])}
    from backend.youtube.service import MONEY_SCOPE
    if MONEY_SCOPE in json.loads(connection['scopes_json']):
        key='youtube-money:'+cid
        with y.db.connect() as c:
            cache=c.execute('SELECT * FROM studio_runs WHERE key=?',(key,)).fetchone()
            if not cache or cache['next_run']<=now:c.execute("INSERT INTO studio_runs VALUES(?,?,'{}') ON CONFLICT(key) DO UPDATE SET next_run=excluded.next_run",(key,now+86400))
        if cache and cache['next_run']>now:money=json.loads(cache['state_json'])
        else:
            try:
                _,_,response=y.api(cid,'GET','https://youtubeanalytics.googleapis.com/v2/reports','analytics.revenue',params=params|{'metrics':'estimatedRevenue','currency':'USD'})
                money=indexed(response)
            except APIError:y.notice('youtube-revenue:'+cid,'Revenue report unavailable','Monetization/report eligibility or monetary scope may be missing. No estimated revenue is invented; check the account.')
            with y.db.connect() as c:c.execute('UPDATE studio_runs SET state_json=? WHERE key=?',(json.dumps(money),key))
    retention_calls=0
    for pid in ids:
        raw=statistics.get(pid,{});snippet=raw.get('snippet',{})
        if snippet and snippet.get('channelId')!=connection['channel_id']:raise PermissionError('Analytics response belongs to another channel')
        r=reports.get(pid,{});s=raw.get('statistics',{});prior=existing.get(pid,{})
        view=r.get('views',int(s['viewCount']) if s.get('viewCount') is not None else None)
        curve=prior.get('retention_curve');retention_at=prior.get('retention_captured_at',0)
        if view and retention_calls<3 and retention_at<now-86400:
            retention_calls+=1;retention_at=now
            try:
                _,_,response=y.api(cid,'GET','https://youtubeanalytics.googleapis.com/v2/reports','analytics.retention',params={'ids':'channel==MINE','startDate':str(start),'endDate':str(end),'dimensions':'elapsedVideoTimeRatio','metrics':'audienceWatchRatio,relativeRetentionPerformance','filters':'video=='+pid})
                columns=[h['name'] for h in response.get('columnHeaders',[])];curve=[dict(zip(columns,row)) for row in response.get('rows',[])] or None
            except APIError:curve=None
        published=None
        if snippet.get('publishedAt'):published=datetime.fromisoformat(snippet['publishedAt'].replace('Z','+00:00')).timestamp()
        data={'views':view,'engaged_views':r.get('engagedViews'),'likes':r.get('likes',int(s['likeCount']) if s.get('likeCount') is not None else None),
              'comments':r.get('comments',int(s['commentCount']) if s.get('commentCount') is not None else None),'shares':r.get('shares'),
              'watch_time_seconds':r['estimatedMinutesWatched']*60 if r.get('estimatedMinutesWatched') is not None else None,
              'average_watch_time_seconds':r.get('averageViewDuration'),'average_percentage_viewed':r.get('averageViewPercentage'),
              'retention_curve':curve,'retention_captured_at':retention_at,'estimated_revenue':money.get(pid,{}).get('estimatedRevenue'),
              'revenue_currency':'USD' if pid in money else None,'published_at':published,'title':snippet.get('title'),
              'raw_report':r,'report_window_days':28,'campaign_qualifying_views':None,'note':'API measurements/estimates; not marketplace-approved views or received income.'}
        metric(y.db,'youtube',cid,pid,data,now)
    with y.db.connect() as c:
        for u in uploads:
            data={'youtube_id':u['youtube_id'],'data_api':statistics.get(u['youtube_id']),'analytics':reports.get(u['youtube_id']),'campaign_qualifying_views':None,'note':'Missing metrics are unknown; platform estimates are separate from received campaign earnings.'}
            c.execute('INSERT INTO youtube_analytics VALUES(?,?,?) ON CONFLICT(upload_id) DO UPDATE SET data_json=excluded.data_json,fetched_at=excluded.fetched_at',(u['id'],json.dumps(data),now))
        c.execute('UPDATE youtube_connections SET analytics_at=? WHERE id=?',(now,cid))
    y.resolve('youtube-analytics:'+cid)
    return {'updated':len(ids),'channel_id':connection['channel_id'],'retention_reports_requested':retention_calls,'revenue_scope_granted':MONEY_SCOPE in json.loads(connection['scopes_json']),'qualifying_campaign_views_updated':False}
