import json
import re
from urllib.parse import urlencode,urlsplit
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.error import HTTPError,URLError


class APIError(Exception):
    def __init__(self,code,reason):
        self.code=code
        self.reason=re.sub(r'[^a-zA-Z0-9_.-]','',str(reason))[:100] or 'requestFailed'
        super().__init__(f'Google API {code}: {self.reason}')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None


class GoogleHTTP:
    """Bounded requests to exact Google hosts; never log bearer tokens, bodies or upload URIs."""
    hosts={'oauth2.googleapis.com','www.googleapis.com','youtubeanalytics.googleapis.com','openidconnect.googleapis.com'}

    def request(self,method,url,token=None,params=None,data=None,headers=None,form=None):
        parsed=urlsplit(url)
        if parsed.scheme!='https' or parsed.hostname not in self.hosts or parsed.port not in (None,443) or parsed.username or parsed.password:
            raise ValueError('Unexpected Google transport destination')
        if params: url+=('?' if not parsed.query else '&')+urlencode(params)
        h=dict(headers or {})
        if token: h['Authorization']='Bearer '+token
        if form is not None: data=urlencode(form).encode();h['Content-Type']='application/x-www-form-urlencoded'
        elif isinstance(data,dict): data=json.dumps(data).encode();h['Content-Type']='application/json'
        request=Request(url,data=data,headers=h,method=method)
        try:
            try: response=build_opener(NoRedirect).open(request,timeout=25)
            except HTTPError as error: response=error
            with response:
                raw=response.read(4*1024*1024+1)
                if len(raw)>4*1024*1024: raise APIError(502,'responseTooLarge')
                try: body=json.loads(raw) if raw else {}
                except (ValueError,UnicodeDecodeError): body={}
                code=response.status
                if code>=400:
                    error=body.get('error',{})
                    reason=error if isinstance(error,str) else next(iter(error.get('errors',[])),{}).get('reason',error.get('status','requestFailed'))
                    raise APIError(code,reason)
                return code,dict(response.headers),body
        except (URLError,TimeoutError,OSError):
            raise APIError(0,'networkInterrupted') from None
