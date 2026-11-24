import asyncio
import time
import logging
from backend.providers.models import DiscoveryInterrupted,RateLimited


async def run_worker(queue, stop: asyncio.Event, discovery=None):
    active = None
    last_schedule=0
    try:
        while not stop.is_set():
            if discovery and time.monotonic()-last_schedule>=1:
                await asyncio.to_thread(discovery.permissions.reconcile)
                await asyncio.to_thread(discovery.schedule_due)
                last_schedule=time.monotonic()
            active = queue.claim()
            if active:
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
