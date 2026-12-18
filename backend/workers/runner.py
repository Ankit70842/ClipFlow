import asyncio
import time
import logging
from backend.providers.models import DiscoveryInterrupted,RateLimited


async def run_worker(queue, stop: asyncio.Event, discovery=None, pipeline=None, business=None, youtube=None, acquisition=None, notifications=None, studio=None, social=None, downloads=None, scheduled_services=True, maintenance=None):
    active = None
    last_schedule=0
    last_business=0
    last_youtube=0
    try:
        while not stop.is_set():
            if scheduled_services and youtube and time.monotonic()-last_youtube>=2:
                try: await asyncio.to_thread(youtube.tick)
                except Exception:
                    youtube.notice('youtube-worker','YouTube worker needs attention','Worker failed outside the upload state machine; persisted work is retained. Check local logs.')
                    logging.exception('YouTube worker failed')
                last_youtube=time.monotonic()
            if business and time.monotonic()-last_business>=15:
                try:
                    if acquisition: await asyncio.to_thread(acquisition.tick)
                    if scheduled_services and notifications: await asyncio.to_thread(notifications.tick)
                    if studio: await asyncio.to_thread(studio.tick)
                    if scheduled_services and social: await asyncio.to_thread(social.tick)
                    await asyncio.to_thread(business.tick)
                    if discovery:
                        from backend.discovery.selection import select_candidates
                        await asyncio.to_thread(select_candidates,business.db,discovery.config(),discovery.clock)
                except Exception:
                    logging.exception('Business loop failed; persisted state retained')
                last_business=time.monotonic()
            if discovery and time.monotonic()-last_schedule>=1:
                await asyncio.to_thread(discovery.permissions.reconcile)
                await asyncio.to_thread(discovery.schedule_due)
                if pipeline:
                    await asyncio.to_thread(pipeline.schedule)
                last_schedule=time.monotonic()
            active = queue.claim()
            if active:
                if maintenance and maintenance.is_job(active['id']):
                    try:
                        await asyncio.to_thread(maintenance.run,active,stop.is_set)
                        queue.finish(active)
                    except Exception as error:
                        from backend.generation.media import Interrupted
                        if isinstance(error,Interrupted) and ('Gaming' in str(error) or 'gaming processes' in str(error)):queue.defer_heavy(active['id'],str(error))
                        else:queue.finish(active,interrupted=isinstance(error,Interrupted),error='Maintenance '+type(error).__name__)
                    active=None;continue
                if downloads and downloads.is_job(active['id']):
                    try:
                        await asyncio.to_thread(downloads.run,active,stop.is_set)
                        queue.finish(active)
                    except Exception as error:
                        from backend.generation.media import Interrupted
                        queue.finish(active,interrupted=isinstance(error,Interrupted),error='Asset download '+type(error).__name__)
                    active=None
                    continue
                heavy=(studio and studio.is_job(active['id'])) or (pipeline and pipeline.is_render(active['id']))
                if heavy and studio:
                    try: await asyncio.to_thread(studio.governor.heavy)
                    except InterruptedError as error:
                        queue.defer_heavy(active['id'],str(error));active=None;continue
                if studio and studio.is_job(active['id']):
                    try:
                        await asyncio.to_thread(studio.run,active,stop.is_set)
                        queue.finish(active)
                    except Exception as error:
                        from backend.generation.media import Interrupted
                        if isinstance(error,Interrupted) and ('Gaming' in str(error) or 'gaming processes' in str(error)):
                            queue.defer_heavy(active['id'],str(error))
                        else: queue.finish(active,interrupted=isinstance(error,Interrupted),error='Original generation '+type(error).__name__)
                    active=None
                    continue
                if pipeline and pipeline.is_render(active['id']):
                    try:
                        await asyncio.to_thread(pipeline.run,active,stop.is_set)
                        queue.finish(active)
                    except Exception as error:
                        from backend.generation.media import Interrupted
                        if isinstance(error,Interrupted) and ('Gaming' in str(error) or 'gaming processes' in str(error)):
                            queue.defer_heavy(active['id'],str(error))
                        else: queue.finish(active,interrupted=isinstance(error,Interrupted),error='Generation '+type(error).__name__)
                    active=None
                    continue
                if active['operation']=='discovery':
                    try:
                        await asyncio.to_thread(discovery.run,active,stop.is_set)
                        queue.finish(active,interrupted=stop.is_set())
                    except Exception as error:
                        # Isolate each provider; safe error codes only, never response bodies or credentials.
                        queue.finish(active,interrupted=isinstance(error,DiscoveryInterrupted),
                            error='Discovery '+type(error).__name__,retry_after=error.retry_after if isinstance(error,RateLimited) else None)
                    active=None
                    continue
                deadline = time.monotonic() + active['duration']
                while time.monotonic() < deadline and not stop.is_set():
                    if queue.get(active['id'])['status'] != 'running':
                        break
                    await asyncio.sleep(.05)
                queue.finish(active, interrupted=stop.is_set())
                active = None
            else:
                await asyncio.sleep(.1)
    finally:
        if active:
            queue.finish(active, interrupted=True)


async def periodic_service(stop,callback,interval,on_error=None):
    """Separate scheduler lane: never waits behind a renderer/download job."""
    while not stop.is_set():
        try:await asyncio.to_thread(callback)
        except Exception:
            logging.exception('Background publishing service failed; persistent state retained')
            if on_error:
                try:on_error()
                except Exception:logging.exception('Could not record background service action')
        try:await asyncio.wait_for(stop.wait(),timeout=interval)
        except asyncio.TimeoutError:pass
