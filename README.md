# ClipFlow

Private Windows content operations studio. **Step 2: automatic discovery and ranking.** FastAPI, React, TypeScript, Vite, SQLite and a durable local worker. No accounts, API keys, subscriptions or model downloads required. No footage is downloaded, edited or published.

Open **Discovered Clips** or **Streamers**, click **Start discovery automation**, and leave the app running. Enabled synthetic and local providers discover, rank and select candidates every 30 minutes. **Discover now** queues an immediate metadata check. Fictional synthetic records are labelled; local media rights start unknown. Candidate handoffs wait for Step 3 and appear in Processing Queue. Use **Providers & history**, **Discovery settings**, **Explain score**, and **Manage permission** for controls and evidence. Publishing stays disabled.

For local files, use `media/inbox/` and optional `.mp4.clipflow.json` sidecars. See [discovery guide](docs/discovery.md) for metadata, scoring formulas, rights states, polling and budgets. Existing Step 1 data upgrades automatically through additive migrations. The previous default database may be emergency-stopped from verification; Start explicitly enables automation.

## Launch on this computer

Double-click **Launch-ClipFlow.cmd** in this folder. It starts the backend, serves the built frontend, starts the background worker and opens your default browser at **http://127.0.0.1:8765**.

Or from PowerShell:

```powershell
cd C:\Users\Ankit\Documents\Smth\clipflow
.\.venv\Scripts\python.exe launcher.py
```

Keep the launcher window open. Press **Ctrl+C** for a clean shutdown. Emergency stop blocks discovery and processing but leaves the application running. A fresh database starts idle; Start automation enables scheduled discovery. **Run demo job** and **Test retry** still exercise the original worker demo handlers. The overview's Synthetic demo view changes illustrative metrics/rows only; stored discovery results have their own source labels. Controls always operate the real local queue.

```powershell
# Check without starting; no installation happens automatically.
.\.venv\Scripts\python.exe launcher.py --check
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Launch-ClipFlow.ps1 -Check
# Start without opening a browser, or choose a different loopback port.
.\.venv\Scripts\python.exe launcher.py --no-browser --port 8766
```

If port 8765 is busy, the launcher prints an understandable error. It also holds an OS file lock per database, so another instance cannot recover or claim its running jobs. Locks release after crashes. The built client and API share one origin and one process; Node and a second web server are not needed for daily use.

## Fresh setup / rebuild

Use a standard Windows Python 3.11+ installation with pip and Node 22.12+ (this machine has Python 3.12.14 and Node 22.19.0). The MSYS Python on PATH has no pip and is not used. A virtual environment has already been created here using the existing Codex Python runtime; do not recreate it for routine use.

```powershell
# Only on a fresh checkout, with your compatible Python executable:
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
cd frontend
npm.cmd ci
npm.cmd run build
cd ..
.\.venv\Scripts\python.exe launcher.py
```

If the reused Codex runtime moves or is removed, recreate `.venv` with a regular Windows Python installation. Runtime data lives in `data/clipflow.db`; future generated media belongs in `media/`. Both are ignored by Git. Back up the database while ClipFlow is stopped, or use SQLite's backup API; copying only the main database while it is running can lose WAL transactions.

## Development and verification

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q --basetemp .cache/pytest-local
cd frontend
npm.cmd run build
npm.cmd audit
cd ..
.\.venv\Scripts\python.exe -m pip_audit --cache-dir .cache/pip-audit
```

Real browser tests require the app running with an isolated database:

```powershell
# Terminal 1
.\.venv\Scripts\python.exe launcher.py --no-browser --database .cache/browser/clipflow.db
# Terminal 2
node tests/browser.mjs
# Step 2 browser suite, using a separate isolated database:
node tests/browser-step2.mjs
```

The browser runner reuses cached Chromium build 1255 when present; otherwise it uses Playwright's installed browser. On a different machine without a browser cache, run `frontend\node_modules\.bin\playwright.cmd install chromium` once. The runner saves screenshots to `docs/screenshots/`. Browser tests expect no real source-clip records and automation idle or emergency-stopped. Use a new test database if that condition changes.

For frontend-only iteration, start the backend with the launcher, then run `npm.cmd run dev` from `frontend/` and visit `http://127.0.0.1:5173`. Vite proxies `/api` to port 8765. Rebuild before normal launcher use. Production client routes use URL hashes, so bookmarks and refresh work without a catch-all serving private files.

## Safety and scope

- Loopback binding, trusted Host validation, exact Origin allowlist, required custom mutation header, no permissive CORS, restrictive security headers and no embedded credentials.
- Private local use trusts the Windows account. There is no multi-user login or protection against malicious software already running as that user. Never bind it to a public interface or tunnel it to the Internet.
- Publishing is disabled in the database and rights gate. Only demo and metadata-discovery operations execute. Permission evidence, commercial reuse, commentary authorization, streamer matching, platform scope, restrictions, revocation and expiry gate future candidate handoffs.
- Credential storage is a documented, fail-closed Windows Credential Manager interface, not an operational secret-storage adapter yet.
- Discovery and ranking work for synthetic and local providers. External provider adapters use injected offline fixtures and cannot be enabled for live access. Analysis, transcription, commentary, rendering, publishing and analytics ingestion remain future modules.

See [Step 2 completion report](docs/step-2-report.md), [discovery guide](docs/discovery.md), [Step 2 review](docs/reviews-step2.md), and the preserved [Step 1 report](docs/step-1-report.md).
