"""Public feeds yield leads, not verified facts. No marketplace scraping or login automation."""
import hashlib
from html.parser import HTMLParser
import ipaddress
import re
import socket
import time
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET
import httpx

ALLOWED_HOSTS = {'ffmpeg.org','www.adobe.com','www.nasa.gov','science.nasa.gov',
    'www.esa.int','www.bfi.org.uk','www.loc.gov','trends.google.com','store.steampowered.com','api.stackexchange.com'}
FEEDS = {'India trends':'https://trends.google.com/trending/rss?geo=IN',
         'NASA':'https://www.nasa.gov/feed/'}


class Text(HTMLParser):
    def __init__(self): super().__init__(); self.parts=[]; self.hidden=0
    def handle_starttag(self, tag, attrs):
        if tag in ('script','style','noscript'): self.hidden += 1
    def handle_endtag(self, tag):
        if tag in ('script','style','noscript'): self.hidden=max(0,self.hidden-1)
    def handle_data(self, data):
        if not self.hidden: self.parts.append(data)


def public_fetch(url, maximum=4*1024*1024):
    u=urlsplit(url)
    if u.scheme!='https' or u.hostname not in ALLOWED_HOSTS or u.port not in (None,443) or u.username or u.password:
        raise ValueError('Use an approved public research/feed source; arbitrary URLs are not fetched')
    for item in socket.getaddrinfo(u.hostname,443,type=socket.SOCK_STREAM):
        if not ipaddress.ip_address(item[4][0]).is_global: raise ValueError('Private network source blocked')
    with httpx.Client(timeout=20,follow_redirects=False,headers={'User-Agent':'ClipFlowLocal/1.0 public-feed-reader'}) as client:
        with client.stream('GET',url) as r:
            r.raise_for_status(); data=bytearray()
            for chunk in r.iter_bytes():
                data.extend(chunk)
                if len(data)>maximum: raise ValueError('Research response exceeds resource limit')
    return bytes(data)


def research_source(url, excerpt, fetch=public_fetch):
    raw=fetch(url); parser=Text();parser.feed(raw.decode('utf8',errors='replace'))
    text=' '.join(' '.join(parser.parts).split())
    if len(excerpt.strip())<25 or ' '.join(excerpt.lower().split()) not in text.lower():
        raise ValueError('Evidence excerpt was not found in the retrieved source')
    return {'url':url,'excerpt':excerpt[:1200],'source_hash':hashlib.sha256(raw).hexdigest(),
        'retrieved_at':time.time(),'verification':'excerpt matched source; factual interpretation still requires review'}


def feed_leads(name, keywords=(), fetch=public_fetch):
    if name not in FEEDS: raise ValueError('Choose a configured permitted public feed')
    raw=fetch(FEEDS[name],maximum=1024*1024)
    if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper(): raise ValueError('Unsafe XML feed rejected')
    tree=ET.fromstring(raw); result=[]
    for item in tree.findall('.//item')[:100]:
        title=(item.findtext('title') or '').strip()[:240]
        if keywords and not any(k.lower() in title.lower() for k in keywords): continue
        link=(item.findtext('link') or '').strip()
        if urlsplit(link).scheme!='https': continue
        traffic=next((c.text for c in item if c.tag.endswith('approx_traffic')),None)
        result.append({'title':title,'url':link,'source':FEEDS[name],
            'demand_signal':traffic,'state':'research_required','observed_at':time.time()})
    return result[:30]


def check_script(script, facts):
    if not script.strip(): raise ValueError('Empty script')
    if re.search(r'https?://|\{\{|<script',script,re.I): raise ValueError('Script contains non-narration content')
    facts_text=' '.join(f['claim'] for f in facts)
    numbers=lambda s:set(re.findall(r'\b\d+(?:\.\d+)?\b',s))
    if numbers(script)-numbers(facts_text): raise ValueError('Script introduces unsupported numerical claims')
    if any(len(claim.get('sources',[]))<2 for claim in facts):
        raise ValueError('Every factual claim needs two recorded source references')
    return {'numeric_grounding':True,'factual_accuracy_guaranteed':False,'human_review_required':True}
