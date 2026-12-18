"""Bounded creator intelligence using official public metadata, never video scraping.

Format hypotheses are not claims of direct playback review or causal retention.
No scripts/footage/voices are downloaded or passed into a generation workflow.
"""
import hashlib,json,re,time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
CATALOG=json.loads(Path(__file__).with_name('creative_catalog.json').read_text(encoding='utf8'))

def seed(db):
    folder=ROOT/'data/creative-intelligence'
    if folder.exists():
        for old in [*folder.glob('study-*.json'),folder/'latest.json']:
            if old.exists() and old.resolve().parent==folder.resolve() and old.stat().st_mtime<time.time()-30*86400:old.unlink()
    with db.connect() as c:
        c.execute("DELETE FROM creative_cases WHERE id LIKE 'youtube:%' AND observed_at<?",(time.time()-30*86400,))
        c.execute('DELETE FROM creative_studies WHERE completed_at<?',(time.time()-30*86400,))
        for creator in CATALOG['creators']:
            c.execute('INSERT INTO creative_creators(id,name,platform,source_url,profile_json) VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,source_url=excluded.source_url,profile_json=excluded.profile_json',
                      (creator['id'],creator['name'],creator['platform'],creator['url'],json.dumps(creator)))
        # One accessible third-party breakdown, not an invented direct Instagram review.
        evidence={'basis':'third-party public breakdown; original Instagram retrieval blocked','source':'https://theaivirals.com/video/frozen-sleeper-wakes-up-in-year-3026-2af18b3e',
                  'original':'https://www.instagram.com/reel/DffMkrzTg5q/','views':None,'likes_display':'527K','comments_display':'2K','engagement_independently_verified':False,'direct_playback_review':False}
        analysis={'hook':'Promise/outcome mismatch raises an immediate why.',
                  'storytelling':'Cold open, rewind, clues, motive reversal.',
                  'animation':'Reported 3D; no direct scene inspection.',
                  'narration':'Second-person storytelling; voice performance unverified.',
                  'pacing':'Layered reveals; cut timings unmeasured.',
                  'captions':'Reported opening POV text; styling unverified.',
                  'engagement':'Reported likes/comments only; views, retention and causality are unknown.',
                  'original_takeaway':'Reuse only the general misinterpretation/reversal device with unrelated characters, conflict and resolution.',
                  'avoid':'Do not copy the cryosleep, robot, romance plot, script, frames or voice.',
                  'basis':'secondary breakdown; not a direct video review','direct_playback_review':False}
        c.execute('INSERT OR IGNORE INTO creative_cases VALUES(?,?,?,?,?,?,?)',('instagram:DffMkrzTg5q','explanators',evidence['original'],'Frozen Sleeper Wakes Up in Year 3026',json.dumps(evidence),json.dumps(analysis),time.time()))

def analyze(creator,video):
    title=video['snippet']['title'];s=video.get('statistics',{})
    number=lambda k:int(s[k]) if s.get(k) is not None else None
    views,likes,comments=number('viewCount'),number('likeCount'),number('commentCount')
    question=bool('?' in title or re.match(r'^(how|why|what|can|would|is|does)\b',title,re.I))
    return {
        'hook':{'title_device':'question/curiosity gap' if question else 'specific situation or conflict','actual_opening_verified':False},
        'storytelling':{'hypothesis':creator['story'],'basis':'creator-level format hypothesis; verify against this individual video'},
        'animation':{'hypothesis':creator['animation'],'frame_analysis_performed':False},
        'narration':{'adaptation_option':creator['narration'],'source_voice_performance_verified':False},
        'pacing':{'adaptation_option':creator['pacing'],'measured_shot_times':None},
        'captions':{'observed_style':None,'original_content_guidance':'Use readable safe-area captions when narration is present; do not add redundant text over a visual gag.'},
        'engagement':{'views':views,'likes':likes,'comments':comments,'likes_per_view':round(likes/views,6) if views and likes is not None else None,
                      'million_view_reference':views is not None and views>=1000000,'retention':None,'causal_explanation_verified':False,'basis':'official YouTube Data API snapshot'},
        'originality':{'avoid':creator['avoid'],'must_change':['premise','cast','setting','conflict','ending','visual identity'],
                      'source_claims_are_not_verified_facts':True},
        'direct_playback_review':False,'analysis_status':'metadata-grounded format hypotheses; visual/timing review incomplete'}

def run(service,job,payload,guard):
    from backend.studio.policy import require_owner_email
    owner_email=require_owner_email()
    seed(service.db);progress=service.status(job['id'])['progress'];selected=progress.get('selected',{});requests=progress.get('requests_total',0)+2
    with service.db.connect() as c:
        account=c.execute("SELECT id FROM youtube_connections WHERE status='connected' AND account_email=? ORDER BY checked_at DESC LIMIT 1",(owner_email,)).fetchone()
    if not account:raise ValueError('Connect the configured owner YouTube account for official public-metadata research')
    # This is an owner/destination read, not an upload or public write.
    if requests>20:raise ValueError('Creative research request cap reached')
    service.progress(job['id'],{'stage':'verifying permitted account','selected':selected,'requests_total':requests})
    service.youtube.verify_destination(account['id'])
    def api(url,operation,params):
        nonlocal requests
        guard();requests+=1
        if requests>min(20,payload.get('max_requests',20)):raise ValueError('Creative research request cap reached')
        service.progress(job['id'],{'stage':'bounded public metadata request','selected':selected,'requests_total':requests})
        return service.youtube.api(account['id'],'GET',url,operation,params=params)[2]
    base='https://www.googleapis.com/youtube/v3/'
    for creator in CATALOG['creators']:
        if creator['platform']!='youtube' or creator['id'] in selected:continue
        response=api(base+'channels','creative.channels',{'part':'snippet,statistics','forHandle':creator['handle']})
        items=response.get('items',[])
        if len(items)!=1:raise ValueError('Approved creator handle did not resolve uniquely: '+creator['id'])
        channel=items[0];channel_id=channel['id']
        with service.db.connect() as c:
            prior=c.execute('SELECT provider_channel_id FROM creative_creators WHERE id=?',(creator['id'],)).fetchone()
            if prior and prior[0] and prior[0]!=channel_id:raise ValueError('Approved creator identity changed; review before researching a replacement')
            c.execute('UPDATE creative_creators SET provider_channel_id=?,verified_at=? WHERE id=?',(channel_id,time.time(),creator['id']))
        response=api(base+'search','creative.search',{'part':'snippet','channelId':channel_id,'type':'video','order':'viewCount' if payload['mode']=='popular' else 'date','maxResults':creator['max_cases']})
        selected[creator['id']]=[v['id']['videoId'] for v in response.get('items',[]) if v.get('id',{}).get('videoId') and v.get('snippet',{}).get('channelId')==channel_id]
        service.progress(job['id'],{'stage':'metadata selection checkpoint','selected':selected,'creators_completed':len(selected),'max_cases':18,'requests_total':requests})
    ids=list(dict.fromkeys(vid for videos in selected.values() for vid in videos))[:17]
    if not ids:raise ValueError('No permitted public video references found')
    response=api(base+'videos','creative.videos',{'part':'snippet,statistics,contentDetails,status','id':','.join(ids)})
    expected={vid:creator for creator,videos in selected.items() for vid in videos};count=0;case_ids={'instagram:DffMkrzTg5q'}
    byid={c['id']:c for c in CATALOG['creators']}
    for video in response.get('items',[]):
        guard();cid=expected.get(video['id'])
        if not cid or video.get('status',{}).get('privacyStatus')!='public':continue
        with service.db.connect() as c:creator=c.execute('SELECT provider_channel_id FROM creative_creators WHERE id=?',(cid,)).fetchone()
        if video['snippet']['channelId']!=creator[0]:raise ValueError('Research video uploader mismatch')
        evidence={'basis':'official YouTube Data API','retrieved_at':time.time(),'published_at':video['snippet'].get('publishedAt'),
                  'duration':video.get('contentDetails',{}).get('duration'),'statistics':video.get('statistics',{}),
                  'description_hash':hashlib.sha256(video['snippet'].get('description','').encode()).hexdigest(),
                  'transcript_downloaded':False,'footage_downloaded':False,'direct_playback_review':False}
        analysis=analyze(byid[cid],video);url='https://www.youtube.com/watch?v='+video['id']
        case_ids.add('youtube:'+video['id'])
        with service.db.connect() as c:c.execute('INSERT INTO creative_cases VALUES(?,?,?,?,?,?,?) ON CONFLICT(source_url) DO UPDATE SET title=excluded.title,evidence_json=excluded.evidence_json,analysis_json=excluded.analysis_json,observed_at=excluded.observed_at',
                                                ('youtube:'+video['id'],cid,url,video['snippet']['title'][:240],json.dumps(evidence),json.dumps(analysis),time.time()))
        count+=1
    study=snapshot(service.db)
    summary={'job_id':job['id'],'selected_creators':7,'sample_cases':count+1,'official_youtube_metadata_cases':count,
             'third_party_instagram_breakdowns':1,'direct_playback_reviews':0,'requests_total':requests,
             'scope':'Hooks/story devices and adaptation hypotheses from public metadata and one sourced breakdown. Captions, narration performance and precise pacing remain unverified without direct review.',
             'originality':'Abstract devices only. No scripts, footage, characters, distinctive plots or voices may be copied.',
             'videos_generated':0,'models_installed':0,'public_enabled':False,'software_api_cost_paise':0}
    folder=ROOT/'data/creative-intelligence';folder.mkdir(parents=True,exist_ok=True)
    with service.db.connect() as c:current_cases=[dict(r) for r in c.execute('SELECT * FROM creative_cases WHERE id IN ('+','.join('?' for _ in case_ids)+')',list(case_ids))]
    engagement=[json.loads(c['analysis_json']).get('engagement') for c in current_cases]
    summary['verified_million_view_references']=sum(isinstance(e,dict) and e.get('million_view_reference') is True for e in engagement)
    output=folder/('study-'+job['id']+'.json');report=summary|{'creators':study['creators'],'cases':current_cases,'recipes':CATALOG['recipes']}
    for old in folder.glob('study-*.json'):
        if old.resolve().parent==folder.resolve() and old.stat().st_mtime<time.time()-30*86400:old.unlink()
    with service.db.connect() as c:c.execute('DELETE FROM creative_studies WHERE completed_at<?',(time.time()-30*86400,))
    output.write_text(json.dumps(report,indent=2),encoding='utf8')
    temporary=folder/'latest.partial.json';temporary.write_text(json.dumps(report,indent=2),encoding='utf8');temporary.replace(folder/'latest.json')
    with service.db.connect() as c:c.execute('INSERT OR REPLACE INTO creative_studies VALUES(?,?,?,?)',(job['id'],json.dumps(summary),str(output),time.time()))
    if count+1<15:raise ValueError('Research sample incomplete; partial findings saved, not claimed as a completed 15–20-video study')
    return summary|{'output':str(output),'database':str(service.db.path)}

def snapshot(db):
    with db.connect() as c:
        creators=[dict(r) for r in c.execute('SELECT * FROM creative_creators ORDER BY id')]
        cases=[dict(r) for r in c.execute('SELECT * FROM creative_cases ORDER BY observed_at DESC LIMIT 20')]
        studies=[dict(r) for r in c.execute('SELECT * FROM creative_studies ORDER BY completed_at DESC LIMIT 5')]
        jobs=[dict(r) for r in c.execute('SELECT m.*,p.status FROM maintenance_jobs m JOIN processing_jobs p ON p.id=m.job_id ORDER BY p.created_at DESC LIMIT 10')]
    return {'creators':creators,'cases':cases,'studies':studies,'jobs':jobs,'recipes':CATALOG['recipes'],
            'notice':'Metadata/secondary-source research is labelled. Direct playback, exact cut timings, captions and causal retention are not assumed. Reference media is never a licensed generation asset.'}
