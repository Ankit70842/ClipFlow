"""Metadata-only local inbox. Never executes, uploads, downloads or decodes media."""
import hashlib
import json
import os
from pathlib import Path
import stat
import time
from backend.providers.models import Creator, Clip, ProviderBase, ProviderError, DiscoveryInterrupted, page_slice


def safe_root(root,allowed_root):
    root,allowed=Path(root).absolute(),Path(allowed_root).resolve()
    try:
        root.resolve().relative_to(allowed)
    except ValueError:
        raise ProviderError('Local inbox must be inside the configured media directory') from None
    for part in (root,*root.parents):
        if part.is_symlink() or (hasattr(part,'is_junction') and part.is_junction()):
            raise ProviderError('Symlinks and junctions are not supported in local inboxes')
        if part==allowed:
            break
    return root.resolve()


class LocalMediaProvider(ProviderBase):
    id='local'
    extensions={'.mp4','.mov','.mkv','.webm'}
    def __init__(self,root,allowed_root=None,db=None,guard=lambda:True,max_files=10000,max_bytes=512*1024**2,clock=time.time,provenance='local'):
        self.root=safe_root(root,allowed_root or root)
        self.db,self.guard,self.clock=db,guard,clock
        self.max_files,self.max_bytes=max_files,max_bytes
        self.provenance=provenance
        if provenance=='submission':
            self.id='submissions'
        self._items=None
        self.bytes_hashed=0

    def _check(self):
        if not self.guard():
            raise DiscoveryInterrupted('Discovery paused or stopped')

    def _digest(self,path,info):
        key=str(path)
        if self.db:
            with self.db.connect() as conn:
                cached=conn.execute('SELECT * FROM local_file_cache WHERE path=?',(key,)).fetchone()
            if cached and (cached['size'],cached['mtime_ns'],cached['ctime_ns'])==(info.st_size,info.st_mtime_ns,info.st_ctime_ns):
                return cached['digest']
        digest=hashlib.sha256()
        with path.open('rb') as stream:
            while chunk:=stream.read(1024**2):
                self._check()
                self.bytes_hashed+=len(chunk)
                if self.bytes_hashed>self.max_bytes:
                    raise ProviderError('Local scan hash budget reached; use smaller inbox batches')
                digest.update(chunk)
        after=path.stat()
        if (info.st_size,info.st_mtime_ns,info.st_ctime_ns)!=(after.st_size,after.st_mtime_ns,after.st_ctime_ns):
            raise ProviderError('Local file changed while hashing; retry after copy completes')
        value=digest.hexdigest()
        if self.db:
            with self.db.connect() as conn:
                conn.execute('INSERT OR REPLACE INTO local_file_cache VALUES(?,?,?,?,?,?)',
                    (key,info.st_size,info.st_mtime_ns,info.st_ctime_ns,value,self.clock()))
                conn.execute('DELETE FROM local_file_cache WHERE path IN (SELECT path FROM local_file_cache ORDER BY seen_at DESC LIMIT -1 OFFSET 20000)')
        return value

    def _scan(self):
        if self._items is not None:
            return self._items
        self._check()
        if not self.root.exists():
            return []
        files=[]
        scanned=0
        # Top-level inbox intentionally avoids recursive traversal and unexpected huge trees.
        with os.scandir(self.root) as entries:
            for entry in entries:
                self._check()
                scanned+=1
                if scanned>20000:
                    raise ProviderError('Local inbox entry limit reached')
                if len(files)>=self.max_files:
                    raise ProviderError('Local inbox file limit reached')
                if Path(entry.name).suffix.lower() in self.extensions and entry.is_file(follow_symlinks=False):
                    info=entry.stat(follow_symlinks=False)
                    if getattr(info,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',1024):
                        continue
                    files.append((Path(entry.path),info))
        items=[]
        for path,info in sorted(files):
            self._check()
            if info.st_size>self.max_bytes:
                raise ProviderError('Local file exceeds the per-scan hash budget')
            digest=self._digest(path,info)
            sidecar=path.with_suffix(path.suffix+'.clipflow.json')
            metadata={}
            if sidecar.exists():
                if sidecar.is_symlink() or sidecar.stat().st_size>65536:
                    raise ProviderError('Unsafe or oversized local metadata sidecar')
                try:
                    metadata=json.loads(sidecar.read_text(encoding='utf-8'))
                    if not isinstance(metadata,dict):
                        raise ValueError
                except (ValueError,OSError):
                    raise ProviderError('Invalid local metadata sidecar') from None
            creator_name=metadata.get('creator','Local Inbox' if self.id=='local' else 'Creator Submission Inbox')
            creator=Creator(external_id=hashlib.sha256(str(creator_name).encode()).hexdigest()[:24],
                name=creator_name,category=metadata.get('category','entertainment'),language=metadata.get('language','und'),
                audience=metadata.get('audience'),provenance=self.provenance,last_active=info.st_mtime)
            try:
                item=Clip(external_id=digest,creator=creator,title=metadata.get('title',path.stem),
                    url=None,published_at=metadata.get('published_at'),duration=metadata.get('duration'),
                    views=metadata.get('views'),likes=metadata.get('likes'),comments=metadata.get('comments'),
                    reliability=.9,provenance=self.provenance,content_hash=digest,local_path=str(path),file_size=info.st_size)
            except ValueError:
                raise ProviderError('Local metadata does not match the documented schema') from None
            items.append(item)
        self._items=items
        return items

    def clips(self,cursor=None,limit=100):
        return page_slice(self._scan(),cursor,limit)

    def creators(self,cursor=None,limit=100):
        creators={c.creator.external_id:c.creator for c in self._scan()}
        return page_slice(list(creators.values()),cursor,limit)

    def authorization(self):
        return {'source_access':'local inbox','commercial_reuse':'unknown','live_tested':False}

    def inventory(self):
        return frozenset(c.content_hash for c in self._scan())
