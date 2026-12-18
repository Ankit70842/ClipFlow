"""Windows user-bound DPAPI encryption, with opaque references and no plaintext tokens on disk."""
import ctypes
from ctypes import wintypes
import hashlib
from pathlib import Path
import secrets
import base64
import time
import os
from urllib.parse import urlencode


class Blob(ctypes.Structure):
    _fields_=[('size',wintypes.DWORD),('data',ctypes.POINTER(ctypes.c_ubyte))]


def _crypt(data,decrypt=False):
    buffer=ctypes.create_string_buffer(data)
    source=Blob(len(data),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte)))
    target=Blob()
    library=ctypes.WinDLL('crypt32',use_last_error=True)
    library.CryptProtectData.argtypes=[ctypes.POINTER(Blob),wintypes.LPCWSTR,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
    library.CryptProtectData.restype=wintypes.BOOL
    library.CryptUnprotectData.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
    library.CryptUnprotectData.restype=wintypes.BOOL
    if decrypt:
        result=library.CryptUnprotectData(ctypes.byref(source),None,None,None,None,1,ctypes.byref(target))
    else:
        result=library.CryptProtectData(ctypes.byref(source),'ClipFlow local credentials',None,None,None,1,ctypes.byref(target))
    if not result:
        raise OSError('Windows credential encryption failed')
    try:
        return ctypes.string_at(target.data,target.size)
    finally:
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.LocalFree.argtypes=[ctypes.c_void_p]
        kernel.LocalFree.restype=ctypes.c_void_p
        kernel.LocalFree(target.data)


class CredentialStore:
    def __init__(self,folder):
        self.folder=Path(folder)

    def _path(self,reference):
        if not __import__('re').fullmatch(r'[a-f0-9]{32}',reference):
            raise ValueError('Invalid credential reference')
        return self.folder/(reference+'.dpapi')

    def write(self,secret):
        self.folder.mkdir(parents=True,exist_ok=True)
        reference=secrets.token_hex(16)
        self._path(reference).write_bytes(_crypt(secret.encode()))
        return reference

    def read(self,reference):
        return _crypt(self._path(reference).read_bytes(),True).decode()

    def replace(self,reference,secret):
        path=self._path(reference);temporary=path.with_suffix('.tmp')
        temporary.write_bytes(_crypt(secret.encode()))
        os.replace(temporary,path)

    def delete(self,reference):
        self._path(reference).unlink(missing_ok=True)


class OAuthPreparation:
    def __init__(self,db):
        self.db=db
        self.store=CredentialStore(db.path.parent/'credentials')

    def prepare(self,platform,client_id,redirect_uri):
        if platform not in ('youtube','instagram') or not client_id.strip() or len(client_id)>300:
            raise ValueError('Choose a supported platform and registered app client ID')
        from urllib.parse import urlsplit
        u=urlsplit(redirect_uri)
        if platform=='youtube':
            if u.scheme!='http' or u.hostname!='127.0.0.1' or not u.port or u.path!='/oauth/callback':
                raise ValueError('YouTube desktop OAuth uses a registered loopback redirect http://127.0.0.1:PORT/oauth/callback')
        else:
            from backend.business.models import public_url
            public_url(redirect_uri)
            if u.path!='/oauth/callback':
                raise ValueError('Instagram OAuth needs a registered public HTTPS /oauth/callback redirect')
        state=secrets.token_urlsafe(32);verifier=secrets.token_urlsafe(48)
        ref=self.store.write(verifier)
        with self.db.connect() as conn:
            old=conn.execute('SELECT verifier_ref FROM oauth_sessions WHERE expires_at<? OR consumed=1',(time.time(),)).fetchall()
            for row in old:
                self.store.delete(row[0])
            conn.execute('DELETE FROM oauth_sessions WHERE expires_at<? OR consumed=1',(time.time(),))
            if conn.execute('SELECT count(*) FROM oauth_sessions').fetchone()[0]>=10:
                self.store.delete(ref);raise ValueError('Too many pending OAuth preparations')
            conn.execute('INSERT INTO oauth_sessions VALUES(?,?,?,?,?,0)',(hashlib.sha256(state.encode()).hexdigest(),platform,ref,redirect_uri,time.time()+600))
        params={'client_id':client_id,'redirect_uri':redirect_uri,'response_type':'code','state':state}
        if platform=='youtube':
            params.update(scope='https://www.googleapis.com/auth/youtube.upload',access_type='offline',
                code_challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('='),code_challenge_method='S256')
            endpoint='https://accounts.google.com/o/oauth2/v2/auth'
        else:
            params.update(scope='instagram_business_basic,instagram_business_content_publish')
            endpoint='https://www.instagram.com/oauth/authorize'
        return {'authorization_url':endpoint+'?'+urlencode(params),'state':state,'mode':'interface preparation only; token exchange and live publishing disabled',
                'redirect_note':'Meta production OAuth generally needs a registered HTTPS redirect; deploy that component only during final integration.'}

    def consume(self,state,platform,redirect_uri):
        key=hashlib.sha256(state.encode()).hexdigest()
        with self.db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row=conn.execute('SELECT * FROM oauth_sessions WHERE state_hash=?',(key,)).fetchone()
            if not row or row['consumed'] or row['expires_at']<time.time() or row['platform']!=platform or row['redirect_uri']!=redirect_uri:
                raise ValueError('OAuth state expired, mismatched, replayed or unknown')
            self.store.read(row['verifier_ref'])
            conn.execute('UPDATE oauth_sessions SET consumed=1 WHERE state_hash=?',(key,));conn.commit()
        self.store.delete(row['verifier_ref'])
        return {'state_validated':True,'connected':False,'live_publishing_enabled':False}
