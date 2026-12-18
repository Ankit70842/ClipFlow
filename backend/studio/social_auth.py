"""Supported token renewal and live destination pinning, independent of publishing."""
import base64,json,time
from types import SimpleNamespace
from pydantic import SecretStr

def graph(connection):
    cfg=json.loads(connection['config_json'])
    host='graph.instagram.com' if connection['platform']=='instagram' and cfg.get('login_mode')=='instagram' else 'graph.facebook.com'
    return 'https://'+host+'/'+cfg.get('graph_version','v27.0')

def verify(social,body):
    token=body.token.get_secret_value();auth={'Authorization':'Bearer '+token};version=body.graph_version
    if body.platform=='instagram' and getattr(body,'login_mode','facebook')=='instagram':
        result=social.http.request('GET',f'https://graph.instagram.com/{version}/me',headers=auth,params={'fields':'user_id,username'})
        result['id']=str(result.get('user_id') or result.get('id') or '')
        if not result['id'] or body.target_id not in ('me',result['id']):raise ValueError('Instagram token belongs to a different account')
        expected='curiosityrendered_' if body.channel_id=='curiosity-rendered' else getattr(body,'expected_username',None)
        if expected and result.get('username','').lower()!=expected.lstrip('@').lower():raise ValueError('Instagram username does not match the pinned destination')
        return result
    if body.platform=='facebook':
        result=social.http.request('GET',f'https://graph.facebook.com/{version}/me',headers=auth,params={'fields':'id,name'})
        if str(result.get('id'))!=body.target_id:raise ValueError('Import a Page token belonging to the selected Facebook Page')
        return result
    if body.platform=='instagram':
        if not getattr(body,'page_id',None):raise ValueError('Facebook-login Instagram connections require their linked Page ID')
        page=social.http.request('GET',f'https://graph.facebook.com/{version}/me',headers=auth,params={'fields':'id,instagram_business_account{id,username}'})
        result=page.get('instagram_business_account',{})
        if str(page.get('id'))!=body.page_id or str(result.get('id'))!=body.target_id:raise ValueError('Page token is not linked to the selected Instagram account')
        expected='curiosityrendered_' if body.channel_id=='curiosity-rendered' else getattr(body,'expected_username',None)
        if expected and result.get('username','').lower()!=expected.lstrip('@').lower():raise ValueError('Instagram username mismatch')
        return result
    if body.platform=='pinterest':
        user=social.http.request('GET','https://api.pinterest.com/v5/user_account',headers=auth)
        board=social.http.request('GET','https://api.pinterest.com/v5/boards/'+body.target_id,headers=auth)
        if not user.get('username') or board.get('owner',{}).get('username')!=user['username']:raise ValueError('Pinterest board is not owned by the authenticated account')
        return {'username':user['username'],'board_id':str(board['id'])}
    raise ValueError('Unsupported account type')

def destination(social,connection,token=None):
    cfg=json.loads(connection['config_json']);token=token or social.store.read(connection['credential_ref'])
    body=SimpleNamespace(platform=connection['platform'],channel_id=connection['channel_id'],target_id=connection['target_id'],token=SecretStr(token),graph_version=cfg.get('graph_version','v27.0'),login_mode=cfg.get('login_mode','facebook'),page_id=cfg.get('page_id'),expected_username=cfg.get('expected_username'))
    actual=verify(social,body);pinned=cfg.get('identity',{})
    if pinned.get('username') and actual.get('username')!=pinned['username']:raise PermissionError('Destination username changed; reconnect and review')
    with social.db.connect() as c:c.execute('UPDATE social_connections SET checked_at=?,last_error=NULL WHERE id=?',(time.time(),connection['id']))
    return actual

def credentials(social,cid):
    with social.lock:
        with social.db.connect() as c:row=c.execute('SELECT * FROM social_connections WHERE id=?',(cid,)).fetchone()
        if not row or row['status']!='identity_verified':raise ValueError('Connect and verify this platform account')
        cfg=json.loads(row['config_json']);now=time.time();expires=cfg.get('expires_at');token=social.store.read(row['credential_ref'])
        if expires and expires<=now:raise PermissionError('Authorization expired; reconnect through local import')
        if expires and expires<now+7*86400:
            fresh=None
            if row['platform']=='instagram' and cfg.get('login_mode')=='instagram':
                if now-cfg.get('issued_at',now)>=86400:
                    fresh=social.http.request('GET','https://graph.instagram.com/refresh_access_token',params={'grant_type':'ig_refresh_token','access_token':token})
            elif row['platform']=='pinterest' and cfg.get('oauth_ref'):
                bundle=json.loads(social.store.read(cfg['oauth_ref']))
                basic=base64.b64encode((bundle['client_id']+':'+bundle['client_secret']).encode()).decode()
                fresh=social.http.request('POST','https://api.pinterest.com/v5/oauth/token',headers={'Authorization':'Basic '+basic},data={'grant_type':'refresh_token','refresh_token':bundle['refresh_token']})
                if fresh.get('refresh_token'):
                    bundle['refresh_token']=fresh['refresh_token']
            if fresh:
                if not fresh.get('access_token') or int(fresh.get('expires_in',0))<=0:raise ValueError('Provider returned no usable refreshed authorization')
                # Verify new grants before replacing the existing encrypted token.
                destination(social,row,fresh['access_token'])
                if row['platform']=='pinterest' and fresh.get('refresh_token'):social.store.replace(cfg['oauth_ref'],json.dumps(bundle))
                social.store.replace(row['credential_ref'],fresh['access_token']);token=fresh['access_token'];cfg.update(expires_at=now+int(fresh['expires_in']),issued_at=now)
                with social.db.connect() as c:c.execute('UPDATE social_connections SET config_json=? WHERE id=?',(json.dumps(cfg),cid))
            elif expires<now+86400:social.studio.action('social-auth:'+cid,'Authorization is expiring for '+row['platform']+'. Reconnect locally; unsupported refresh grants are never fabricated.')
        with social.db.connect() as c:return c.execute('SELECT * FROM social_connections WHERE id=?',(cid,)).fetchone(),token

def maintenance(social):
    now=time.time();key='social-credentials'
    with social.db.connect() as c:
        prior=c.execute('SELECT next_run FROM studio_runs WHERE key=?',(key,)).fetchone()
        if prior and prior[0]>now:return
        c.execute("INSERT INTO studio_runs VALUES(?,?,'{}') ON CONFLICT(key) DO UPDATE SET next_run=excluded.next_run",(key,now+3600))
        rows=c.execute("SELECT id FROM social_connections WHERE status='identity_verified' AND platform!='telegram'").fetchall()
    for row in rows:
        try:
            connection,token=credentials(social,row['id']);destination(social,connection,token)
        except Exception:social.studio.action('social-auth:'+row['id'],'Platform authorization needs attention. Import a renewed credential locally; public publishing remains gated.')
