import hashlib
import json
import re
from urllib.parse import urlsplit,parse_qs,urlencode,urlunsplit


def canonical_url(value):
    if not value:
        return None
    try:
        url=urlsplit(value)
        host=(url.hostname or '').lower().removeprefix('www.')
        if url.scheme not in ('http','https') or not host or url.username or url.password or url.port not in (None,80,443):
            raise ValueError
        query=parse_qs(url.query)
        path=re.sub('/+','/',url.path).rstrip('/') or '/'
        if host in ('youtu.be','youtube.com','m.youtube.com'):
            video=path.strip('/') if host=='youtu.be' else (path.split('/')[2] if path.startswith(('/shorts/','/live/')) else query.get('v',[''])[0])
            if video:
                return 'https://youtube.com/watch?'+urlencode({'v':video})
        if host=='twitch.tv' and '/clip/' in path:
            return 'https://clips.twitch.tv/'+path.rsplit('/',1)[-1]
        # Preserve unknown identity parameters rather than falsely merging distinct URLs.
        excluded={'feature','fbclid','gclid','token','signature','key','auth','access_token'}
        kept={k:query[k][0] for k in query if not k.lower().startswith('utm_') and k.lower() not in excluded}
        return urlunsplit(('https',host,path,urlencode(sorted(kept.items())),''))
    except (ValueError,IndexError):
        raise ValueError('Invalid source URL') from None


def metadata_fingerprint(clip):
    # No weak title-only dedupe: require a title, creator, duration and timestamp.
    if clip.duration is None or clip.published_at is None:
        return None
    fields=[' '.join(clip.title.casefold().split()),' '.join(clip.creator.name.casefold().split()),round(clip.duration),int(clip.published_at)]
    return hashlib.sha256(json.dumps(fields,ensure_ascii=False).encode()).hexdigest()


def identities(provider_id,clip):
    values=[f'provider:{provider_id}:{clip.external_id}']
    url=canonical_url(clip.url)
    fingerprint=metadata_fingerprint(clip)
    if url:
        values.append('url:'+url)
    if fingerprint:
        values.append('metadata:'+fingerprint)
    if clip.content_hash:
        values.append('sha256:'+clip.content_hash)
    return values,url,fingerprint or hashlib.sha256(values[0].encode()).hexdigest()


class PerceptualFingerprint:
    """Future visual/audio near-duplicate detector. No media analysis in Step 2."""
    def video(self,path):
        raise NotImplementedError('Perceptual video fingerprints are reserved for a later milestone')

    def audio(self,path):
        raise NotImplementedError('Perceptual audio fingerprints are reserved for a later milestone')
