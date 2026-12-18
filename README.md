# ClipFlow

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=111827)
![TypeScript](https://img.shields.io/badge/TypeScript-5-3178C6?logo=typescript&logoColor=white)
![Platform](https://img.shields.io/badge/platform-Windows-0078D4?logo=windows&logoColor=white)

ClipFlow is a local-first Windows studio for discovering source-video candidates, reviewing rights, creating short-form drafts, and managing campaign workflows. The application combines a FastAPI backend and SQLite-backed workers with a React/TypeScript dashboard. It is designed for local use, not as a hosted service.

![ClipFlow dashboard in labeled demonstration mode](docs/screenshots/overview-demo.png)

## Features

- Discover and rank metadata candidates from configured and local sources.
- Record source permissions and rights evidence before processing or making artifacts available.
- Create campaign-based clips with local transcription, optional commentary or narration, captions, rendering, and quality checks.
- Manage durable jobs, review queues, business records, and local notifications.
- Keep synthetic examples and simulated business outcomes separate from source media and financial records.

## Technology and architecture

| Area | Technologies |
|---|---|
| Backend and API | Python 3.11+, FastAPI, Pydantic |
| Dashboard | React, TypeScript, Vite |
| State and jobs | SQLite, additive migrations, persistent local workers |
| Media | FFmpeg, optional local Faster Whisper / llama.cpp models, Windows speech |

`backend/discovery/` handles providers, permissions, scoring, and candidate selection. `backend/generation/` contains transcription, commentary, rendering, and artifact handling. `backend/business/`, `backend/youtube/`, and `backend/studio/` hold their respective workflows; `frontend/src/` implements the dashboard. `launcher.py` starts the local API, built frontend, and worker in one process.

```mermaid
flowchart LR
    Sources[Local or configured sources] --> Discovery[Discovery and rights review]
    Discovery --> Queue[Persistent SQLite job queue]
    Queue --> Media[Local transcription and rendering]
    Media --> Review[Human review and quality checks]
    Review --> Publishing[Optional gated publishing integrations]
```

## Prerequisites and installation

The documented workflow uses Windows, Python 3.11 or newer, and Node.js 22.12 or newer. From a fresh checkout:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
cd frontend
npm.cmd ci
npm.cmd run build
cd ..
```

Optional speech, language, and media models are stored locally and are not part of this repository. Model setup is separate from application installation; review its requirements before downloading or configuring any model.

## Start the application

Double-click `Launch-ClipFlow.cmd`, or run:

```powershell
.\.venv\Scripts\python.exe launcher.py
```

The dashboard binds to `127.0.0.1:8765`. Keep the process running while local jobs execute. Use `launcher.py --check` to check setup, `--port 8766` to choose another loopback port, or `--database PATH` to use an isolated database. For frontend development, run `npm.cmd run dev` in `frontend/`; Vite proxies API requests to the local backend.

## Configuration and local data

The standard launcher uses command-line options; no root `.env` file is needed. Owner-only Google workflows require `CLIPFLOW_OWNER_EMAIL` to be set in the launch environment, for example:

```powershell
$env:CLIPFLOW_OWNER_EMAIL = "your-owner-account@example.com"
```

The default database is `data/clipflow.db`; local media belongs under `media/`. Both locations are ignored by Git. Use a separate database path for tests and demonstrations. Back up the database while the app is stopped or use SQLite's backup API so WAL transactions are preserved.

The local server intentionally binds to loopback and trusts the current Windows user; it is not a multi-user service. Do not expose it to a network or tunnel. Credentials, account state, source media, generated videos, model weights, and runtime databases must remain local.

## Project status and limitations

This is an actively developed application with functional local discovery, rights review, job management, and media-generation workflows. Optional models and compatible local media tooling are required for some generation features. External provider integrations and real account publishing remain gated or incomplete; successful local rendering is not evidence that a video was published. Consult the current module map for feature boundaries.

ClipForge can optionally reuse a neighboring ClipFlow Python environment or model cache. ClipFlow itself does not require ClipForge or any other sibling project.

## License

No project-level license is declared for ClipFlow. Third-party dependency terms remain separate.

## Development and documentation

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q --basetemp .cache/pytest-local
cd frontend
npm.cmd run build
cd ..
```

Browser tests use an isolated local database and the commands documented alongside the test scripts. See [module map](docs/modules.md), [architecture](docs/architecture.md), and [discovery guide](docs/discovery.md) for implementation details and known boundaries.
