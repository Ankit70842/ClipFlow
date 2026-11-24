"""Repeatable metadata-only benchmark using an isolated temporary database."""
from pathlib import Path
import json
import tempfile
import time
import tracemalloc
from backend.database import Database
from backend.discovery.engine import DiscoveryEngine
from backend.providers.synthetic import SyntheticProvider
from backend.workers.queue import Queue


def main():
    root=Path(__file__).resolve().parents[1]
    (root/'.cache').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root/'.cache') as temp:
        db=Database(Path(temp)/'benchmark.db')
        db.migrate()
        clock=lambda:1795564800
        queue=Queue(db,clock=clock)
        queue.control('start')
        engine=DiscoveryEngine(db,queue,media_root=Path(temp)/'media',clock=clock,providers={'synthetic':SyntheticProvider(count=5000,clock=clock)})
        def discover():
            engine.discover_now('synthetic')
            job=queue.claim()
            started=time.perf_counter()
            counts=engine.run(job)
            elapsed=time.perf_counter()-started
            queue.finish(job)
            return counts,elapsed
        tracemalloc.start()
        first,seconds=discover()
        _,peak=tracemalloc.get_traced_memory()
        tracemalloc.stop()
        repeated,repeat_seconds=discover()
        queries=[]
        for _ in range(20):
            start=time.perf_counter()
            engine.clips(limit=25,category='gaming')
            queries.append((time.perf_counter()-start)*1000)
        result={'records':engine.clips()['total'],'first_discovery_seconds_with_memory_tracking':round(seconds,3),
            'repeat_discovery_seconds':round(repeat_seconds,3),'first_run':first,'repeat_run':repeated,
            'peak_traced_python_mb':round(peak/1024**2,2),'filtered_page_p95_ms':round(sorted(queries)[18],2),
            'database_bytes':db.path.stat().st_size,'processing_or_downloads':False}
        assert result['records']==5000 and repeated['discovered']==0
        (root/'docs/performance-step2.json').write_text(json.dumps(result,indent=2))
        print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
