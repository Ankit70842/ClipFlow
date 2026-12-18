"""One-second isolated background/recovery check; never uses production content."""
import asyncio,json,os,subprocess,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.database import Database
from backend.workers.queue import Queue
from backend.workers.runner import run_worker
from backend.business.service import Business
from backend.notifications import Notifications

folder=Path(__file__).resolve().parents[1]/'data/background-smoke'
folder.mkdir(exist_ok=True);db=Database(folder/'jobs.db');db.migrate();q=Queue(db)
if len(sys.argv)==1:
    if q.state()['state']=='idle':q.control('start')
    job=q.enqueue('demo_success','background-recovery-smoke-v1',duration=.2,retry_delay=0)
    if job['status']=='pending':q.claim()
    child=subprocess.Popen([sys.executable,__file__,'--resume',job['id'],str(os.getpid())],creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    print(json.dumps({'job_id':job['id'],'background_pid':child.pid,'result':str(folder/'result.json')}))
else:
    job_id=sys.argv[2];q.recover()
    async def short_run():
        stop=asyncio.Event();worker=asyncio.create_task(run_worker(q,stop))
        await asyncio.sleep(1);stop.set();await worker
    asyncio.run(short_run());job=q.get(job_id)
    n=Notifications(Business(db,q),8765);n.deliver_jobs()
    (folder/'result.json').write_text(json.dumps({'job_id':job_id,'status':job['status'],'attempts':job['attempts'],'detached_worker_pid':os.getpid(),'launcher_pid':int(sys.argv[3]),'production_database_used':False},indent=2))
