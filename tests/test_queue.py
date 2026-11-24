from backend.database import Database
from backend.workers.queue import Queue
import pytest
from concurrent.futures import ThreadPoolExecutor


@pytest.fixture
def queue(tmp_path):
    db = Database(tmp_path / 'queue.db')
    db.migrate()
    return Queue(db)


def test_demo_job_survives_restart_and_completes(tmp_path):
    db = Database(tmp_path / 'jobs.db')
    db.migrate()
    queue = Queue(db)
    job = queue.enqueue('demo_success', 'stable-key', duration=0)
    assert Queue(db).get(job['id'])['status'] == 'pending'
    assert queue.claim() is None
    queue.control('start')
    claimed = queue.claim()
    assert claimed['status'] == 'running'
    queue.finish(claimed)
    assert queue.get(job['id'])['status'] == 'completed'


def test_retry_backoff_exhaustion_and_manual_retry(queue):
    clock = [100.0]
    queue.clock = lambda: clock[0]
    job = queue.enqueue('demo_fail', 'failure', max_retries=1, retry_delay=5)
    queue.control('start')
    queue.finish(queue.claim())
    assert queue.get(job['id'])['status'] == 'retry_scheduled'
    assert queue.claim() is None
    clock[0] = 105
    queue.finish(queue.claim())
    assert queue.get(job['id'])['status'] == 'failed'
    assert queue.retry_failed() == 1
    assert queue.get(job['id'])['attempts'] == 0


def test_pause_resume_and_emergency_stop_win_over_completion(queue):
    job = queue.enqueue('demo_success', 'cancel')
    queue.control('start')
    active = queue.claim()
    pending = queue.enqueue('demo_success', 'wait-for-control')
    queue.control('pause')
    assert queue.claim() is None
    queue.control('resume')
    queue.control('emergency_stop')
    queue.finish(active)
    assert queue.get(job['id'])['status'] == 'cancelled'
    assert queue.get(pending['id'])['status'] == 'pending'
    assert queue.claim() is None
    with pytest.raises(ValueError):
        queue.control('resume')
    queue.control('start')
    assert queue.claim()['id'] == pending['id']


def test_recovery_consumes_retry_budget_and_preserves_stop(queue):
    job = queue.enqueue('demo_success', 'interrupted', max_retries=0)
    queue.control('start')
    queue.claim()
    reopened = Queue(queue.db)
    reopened.recover()
    assert reopened.get(job['id'])['status'] == 'failed'
    reopened.control('emergency_stop')
    assert Queue(queue.db).state()['state'] == 'emergency_stopped'


def test_duplicate_and_concurrent_claims(queue):
    job = queue.enqueue('demo_success', 'same')
    assert queue.enqueue('demo_success', 'same')['id'] == job['id']
    queue.control('start')
    with ThreadPoolExecutor(max_workers=4) as pool:
        claims = list(pool.map(lambda _: queue.claim(), range(8)))
    assert sum(j is not None for j in claims) == 1


def test_cancel_pending_and_retry_scheduled(queue):
    job = queue.enqueue('demo_success', 'pending')
    assert queue.cancel(job['id'])['status'] == 'cancelled'
    with pytest.raises(ValueError):
        queue.cancel(job['id'])
    with pytest.raises(KeyError):
        queue.cancel('missing')
    retry = queue.enqueue('demo_fail_once','retry-cancel',retry_delay=20)
    queue.control('start')
    queue.finish(queue.claim())
    assert queue.get(retry['id'])['status'] == 'retry_scheduled'
    assert queue.cancel(retry['id'])['status'] == 'cancelled'
