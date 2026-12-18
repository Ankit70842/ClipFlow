"""Observed public problem signals, not guaranteed demand or projected earnings."""
import html
import json
import time
from urllib.parse import urlencode
from backend.studio.models import Idea
from backend.studio.research import public_fetch


def discover(studio,fetch=public_fetch):
    now=time.time();key='opportunity-discovery'
    with studio.db.connect() as c:
        last=c.execute('SELECT * FROM studio_runs WHERE key=?',(key,)).fetchone()
        if last and last['next_run']>now: return {'cached':True,'next_run':last['next_run']}
        c.execute('INSERT INTO studio_runs VALUES(?,?,\'{}\') ON CONFLICT(key) DO UPDATE SET next_run=excluded.next_run',(key,now+12*3600))
    params={'site':'superuser','sort':'votes','order':'desc','pagesize':20,'fromdate':int(now-30*86400)}
    response=json.loads(fetch('https://api.stackexchange.com/2.3/questions?'+urlencode(params),maximum=1024*1024))
    if response.get('error_id'): raise ValueError('Official demand API rejected request; no browser scraping attempted')
    backoff=response.get('backoff',0)
    with studio.db.connect() as c:
        c.execute('UPDATE studio_runs SET next_run=?,state_json=? WHERE key=?',
            (now+max(12*3600,int(backoff)),json.dumps({'quota_remaining':response.get('quota_remaining'),'backoff':backoff}),key))
    count=0
    for question in response.get('items',[])[:20]:
        title=html.unescape(question.get('title',''))[:160];tags=question.get('tags',[]);text=(title+' '+' '.join(tags)).lower()
        if not any(k in text for k in ('windows','browser','extension','convert','calculate','software','utility','tool','game')): continue
        kind=('calculator' if any(k in text for k in ('calculate','calculator')) else
              'extension' if any(k in text for k in ('browser','chrome','firefox','extension')) else
              'small_game' if 'game' in text else 'windows_utility' if 'windows' in text else 'existing_software')
        votes=max(0,int(question.get('score',0)));answers=int(question.get('answer_count',0));url=question.get('link','')
        if not url.startswith('https://'): continue
        studio.save_idea(Idea(kind=kind,title='Investigate: '+title,demand_evidence=f'Public Super User question: {title}. Observed score {votes}; answers {answers}. One observed problem signal, not proof of market demand or willingness to pay. Attribution/source: {url}. Do not reuse answer text/code without its license.',
            source_urls=[url],demand_score=min(.8,.15+votes*.06+(.1 if answers==0 else 0)),manual_minutes=30))
        count+=1
    return {'observed_proposals':count,'quota_remaining':response.get('quota_remaining'),'paid_api_cost_paise':0,
        'source':'Official Stack Exchange API; public question metadata only','build_or_deploy_performed':False}
