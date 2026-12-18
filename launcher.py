"""One process serves the backend, built frontend, and durable worker."""
import argparse
import importlib.util
from pathlib import Path
import socket
import signal
import sys
import threading
import time
import urllib.request
import webbrowser
import json

ROOT = Path(__file__).resolve().parent


def check_dependencies():
    if sys.version_info < (3, 11):
        raise RuntimeError('Python 3.11 or newer is required. See README.md setup instructions.')
    for package in ('fastapi','uvicorn','pydantic'):
        if importlib.util.find_spec(package) is None:
            raise RuntimeError(f'Missing {package}. Run .venv\\Scripts\\python -m pip install -r requirements.lock.txt')
    if not (ROOT / 'frontend/dist/index.html').is_file():
        raise RuntimeError('Dashboard build is missing. Run: cd frontend; npm.cmd ci; npm.cmd run build')
    return {'python':sys.version.split()[0],'backend':'ready','frontend':'ready'}


def open_when_ready(server, port):
    deadline = time.monotonic()+30
    while time.monotonic() < deadline and not server.should_exit:
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health',timeout=1) as response:
                if response.status == 200:
                    webbrowser.open(f'http://127.0.0.1:{port}')
                    return
        except OSError:
            time.sleep(.2)


def main():
    parser = argparse.ArgumentParser(description='Launch the private ClipFlow studio')
    parser.add_argument('--check',action='store_true',help='Check dependencies without starting')
    parser.add_argument('--no-browser',action='store_true')
    parser.add_argument('--port',type=int,default=8765)
    parser.add_argument('--database',type=Path,default=ROOT/'data/clipflow.db')
    args = parser.parse_args()
    try:
        if not 1024 <= args.port <= 65535:
            raise RuntimeError('Choose a local port between 1024 and 65535.')
        print('ClipFlow dependency check:', check_dependencies())
        if args.check:
            return 0
        # Reserve the port until uvicorn takes ownership, avoiding a check-then-bind race.
        sock = socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        try:
            sock.bind(('127.0.0.1',args.port))
        except OSError:
            sock.close()
            if not args.no_browser and args.database.resolve()==(ROOT/'data/clipflow.db').resolve():
                try:
                    with urllib.request.urlopen(f'http://127.0.0.1:{args.port}/api/health',timeout=2) as response: current=json.load(response)
                    if current.get('application')=='ClipFlow' and current.get('production') and current.get('database_name')=='clipflow.db':
                        webbrowser.open(f'http://127.0.0.1:{args.port}');print('Opened the running production workspace.');return 0
                except (OSError,ValueError): pass
            raise RuntimeError(f'Port {args.port} is in use. ClipFlow may already be running. Open http://127.0.0.1:{args.port} or choose --port.') from None
        import uvicorn
        from backend.app import create_app
        app=create_app(args.database,port=args.port)
        server = uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=args.port,access_log=False,timeout_graceful_shutdown=10))
        app.state.request_shutdown=lambda: setattr(server,'should_exit',True)
        if hasattr(signal,'SIGBREAK'):
            signal.signal(signal.SIGBREAK,lambda *_: setattr(server,'should_exit',True))
        if not args.no_browser:
            threading.Thread(target=open_when_ready,args=(server,args.port),daemon=True).start()
        print(f'ClipFlow: http://127.0.0.1:{args.port} · Press Ctrl+C to shut down cleanly.',flush=True)
        try:
            try:
                server.run(sockets=[sock])
            except KeyboardInterrupt:
                # Uvicorn has completed its lifespan cleanup before re-raising Ctrl+C.
                print('ClipFlow shut down cleanly.')
        finally:
            sock.close()
        return 0 if server.started else 1
    except (RuntimeError,OSError) as exc:
        print(f'ClipFlow could not start: {exc}',file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
