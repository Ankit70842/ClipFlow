from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from uuid import uuid4
import asyncio
import shutil
import sqlite3
import stat

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
from backend.database import Database
from backend.process_lock import ProcessLock
from backend.workers.queue import Queue
from backend.workers.runner import run_worker
from backend.discovery.engine import DiscoveryEngine
from backend.discovery.routes import discovery_router
from backend.providers.models import ProviderError

ROOT = Path(__file__).resolve().parents[1]
TABLES = {'streamers','content_permissions','source_clips','generated_videos','publishing_accounts','scheduled_posts','published_posts','analytics_snapshots','error_logs'}


def storage_size(paths):
    total = 0
    for path in paths:
        try:
            info = path.stat()
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
        except FileNotFoundError:
            continue  # SQLite checkpoints and media cleanup can remove listed files.
    return total


class DemoJob(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['demo_success','demo_fail_once','demo_fail'] = 'demo_success'
    idempotency_key: str = Field(default_factory=lambda: str(uuid4()),min_length=1,max_length=128)
    max_retries: int = Field(default=2,ge=0,le=5)
    retry_delay: float = Field(default=2,ge=0,le=300,allow_inf_nan=False)
    duration: float = Field(default=1,ge=0,le=30,allow_inf_nan=False)


def create_app(db_path=None, worker_enabled=True, port=8765, media_root=None, discovery_providers=None):
    db = Database(Path(db_path) if db_path else ROOT / 'data' / 'clipflow.db')
    queue = Queue(db)
    discovery = DiscoveryEngine(db,queue,media_root=media_root,providers=discovery_providers)

    @asynccontextmanager
    async def lifespan(app):
        lock = ProcessLock(db.path.with_suffix('.lock'))
        stop, task = asyncio.Event(), None
        try:
            db.migrate()
            queue.recover()
            discovery.permissions.reconcile()
            with db.connect() as conn:
                conn.execute("UPDATE discovery_runs SET status='interrupted',error_code='ProcessRestart',finished_at=? WHERE status='running'",(discovery.clock(),))
            if worker_enabled:
                task = asyncio.create_task(run_worker(queue,stop,discovery))
            app.state.worker_task=task
            yield
        finally:
            stop.set()
            if task:
                await task
            lock.close()

    app = FastAPI(title='ClipFlow',version='0.2.0',lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None,
                  telemetry={'auto_configure':False,'tracing':False,'metrics':False,'logs':False,'operation_spans':False})
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=['127.0.0.1','localhost'])
    origins = {f'http://127.0.0.1:{port}',f'http://localhost:{port}', 'http://127.0.0.1:5173'}

    @app.middleware('http')
    async def local_boundary(request: Request, call_next):
        origin = request.headers.get('origin')
        if origin and origin not in origins:
            return JSONResponse({'detail':'Cross-origin access denied'},status_code=403)
        if request.method not in ('GET','HEAD') and request.headers.get('x-clipflow-request') != '1':
            return JSONResponse({'detail':'ClipFlow request header required'},status_code=403)
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        return response

    @app.exception_handler(ValueError)
    async def conflict(request, exc):
        return JSONResponse({'detail':str(exc)},status_code=409)

    @app.exception_handler(KeyError)
    async def missing(request, exc):
        return JSONResponse({'detail':'Record not found'},status_code=404)

    @app.exception_handler(sqlite3.Error)
    async def database_error(request, exc):
        return JSONResponse({'detail':'Database operation failed; check storage availability and retry.'},status_code=503)

    @app.exception_handler(ProviderError)
    async def provider_error(request,exc):
        return JSONResponse({'detail':str(exc)},status_code=409)

    @app.get('/api/health')
    def health():
        with db.connect() as conn:
            result = conn.execute('PRAGMA quick_check').fetchone()[0]
        task=getattr(app.state,'worker_task',None)
        return {'database':result,'worker':('enabled' if task and not task.done() else 'unavailable') if worker_enabled else 'disabled','ffmpeg':'available' if shutil.which('ffmpeg') else 'not configured','publishing':'disabled'}

    @app.get('/api/overview')
    def overview():
        with db.connect() as conn:
            counts = {table:conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0] for table in ('source_clips','generated_videos','scheduled_posts','published_posts')}
            counts['failed_jobs'] = conn.execute("SELECT count(*) FROM processing_jobs WHERE status='failed'").fetchone()[0]
            counts['active_jobs'] = conn.execute("SELECT count(*) FROM processing_jobs WHERE status IN ('pending','running','retry_scheduled')").fetchone()[0]
            counts['discovered_creators']=conn.execute('SELECT count(*) FROM creator_profiles').fetchone()[0]
            counts['queued_candidates']=conn.execute("SELECT count(*) FROM candidate_tasks WHERE status='queued'").fetchone()[0]
            counts['rights_blocked']=conn.execute("SELECT count(*) FROM creator_rights WHERE status!='authorized'").fetchone()[0]
            activity = [dict(r) for r in conn.execute('SELECT * FROM error_logs ORDER BY created_at DESC LIMIT 8')]
        size = storage_size(db.path.parent.glob(db.path.name+'*'))
        media = ROOT / 'media'
        size += storage_size(media.rglob('*')) if media.exists() else 0
        return {'automation':queue.state(),'counts':counts,'storage_bytes':size,'free_bytes':shutil.disk_usage(db.path.parent).free,'activity':activity,'publishing_enabled':False}

    @app.post('/api/automation/{action}')
    def control(action: Literal['start','pause','resume','emergency_stop']):
        return queue.control(action)

    @app.get('/api/jobs')
    def jobs(limit: int=Query(100,ge=1,le=200),offset: int=Query(0,ge=0)):
        return queue.list(limit,offset)

    @app.post('/api/jobs',status_code=201)
    def enqueue(job: DemoJob):
        return queue.enqueue(job.kind,job.idempotency_key,job.max_retries,job.retry_delay,job.duration)

    @app.post('/api/jobs/retry-failed')
    def retry():
        return {'retried':queue.retry_failed()}

    @app.get('/api/jobs/{job_id}')
    def job(job_id: str):
        return queue.get(job_id)

    @app.post('/api/jobs/{job_id}/cancel')
    def cancel(job_id: str):
        return queue.cancel(job_id)

    @app.get('/api/records/{table}')
    def records(table: str, limit: int=Query(100,ge=1,le=200),offset: int=Query(0,ge=0)):
        if table not in TABLES:
            raise HTTPException(404,'Unknown collection')
        with db.connect() as conn:
            return [dict(r) for r in conn.execute(f'SELECT * FROM {table} ORDER BY created_at DESC LIMIT ? OFFSET ?', (limit,offset))]

    app.include_router(discovery_router(discovery))
    if (ROOT / 'frontend/dist').exists():
        app.mount('/',StaticFiles(directory=ROOT / 'frontend/dist',html=True),name='dashboard')
    return app
