import hashlib,io
from types import SimpleNamespace
import pytest
from backend.database import Database
from backend.workers.queue import Queue
from backend.workers.downloads import Downloads,AssetDownload
from backend.notifications import Notifications

def setup(tmp_path):
    db=Database(tmp_path/'jobs.db');db.migrate();q=Queue(db);q.control('start');return db,q

def test_download_resumes_existing_bytes_and_notifies_once(tmp_path):
    db,q=setup(tmp_path);payload=b'authorized free test asset'
    class Response(io.BytesIO):
        status=206
        headers={'Content-Range':f'bytes 4-{len(payload)-1}/{len(payload)}'}
    class HTTP:
        def open(self,request,timeout):
            assert request.get_header('Range')=='bytes=4-'
            return Response(payload[4:])
    d=Downloads(db,q,tmp_path/'assets',HTTP());spec=AssetDownload(url='https://huggingface.co/example/asset',expected_bytes=len(payload),sha256=hashlib.sha256(payload).hexdigest(),evidence='Authorized free test asset owned by test fixture',free_authorized_asset=True)
    queued=d.enqueue(spec);d.root.mkdir();(d.root/(queued['job_id']+'.part')).write_bytes(payload[:4])
    claimed=q.claim();d.run(claimed);q.finish(claimed)
    assert (d.root/(claimed['id']+'.asset')).read_bytes()==payload
    assert d.enqueue(spec)['duplicate']
    n=Notifications(SimpleNamespace(db=db),8765);sent=[];n.local=lambda *args:sent.append(args)
    n.deliver_jobs();n.deliver_jobs();assert len(sent)==1

def test_notification_failures_are_bounded(tmp_path):
    db,q=setup(tmp_path);q.enqueue('demo_success','notice',duration=0);q.finish(q.claim())
    n=Notifications(SimpleNamespace(db=db),8765)
    def fail(*args):raise OSError('Unavailable desktop')
    n.local=fail
    for _ in range(4):n.deliver_jobs()
    with db.connect() as c:
        r=c.execute('select status,attempts from job_notifications').fetchone();assert tuple(r)==('failed',3)

def test_download_rejects_unapproved_hosts_and_bad_checksum(tmp_path):
    spec=dict(url='https://127.0.0.1/secret',expected_bytes=3,sha256='0'*64,evidence='Authorized fixture with documented permission',free_authorized_asset=True)
    with pytest.raises(ValueError):AssetDownload(**spec)
    db,q=setup(tmp_path);d=Downloads(db,q,tmp_path/'assets');spec['url']='https://huggingface.co/example/asset'
    queued=d.enqueue(AssetDownload(**spec));d.root.mkdir();p=d.root/(queued['job_id']+'.part');p.write_bytes(b'bad')
    with pytest.raises(ValueError,match='checksum'):d.run(q.claim())
    assert not p.exists()
