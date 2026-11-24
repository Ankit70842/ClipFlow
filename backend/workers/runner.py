import asyncio
import time


async def run_worker(queue, stop: asyncio.Event):
    active = None
    try:
        while not stop.is_set():
            active = queue.claim()
            if active:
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
