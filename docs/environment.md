# Environment and installation record

Inspected during Step 1, 2026-11-25 (Asia/Calcutta).

| Item | Observed / action |
|---|---|
| OS | Windows, native PowerShell and cmd launchers |
| Python on PATH | MSYS UCRT Python, no pip; not used |
| Reused Python | Existing Codex runtime, Python 3.12.14; project-local `.venv` created |
| Other cached environments | `ai/100x/.venv` contains Torch 2.11.0+cu128; untouched |
| Node | Existing 22.19.0; npm 10.9.3 |
| GPU | NVIDIA GeForce RTX 4050 Laptop GPU, 6,141 MiB VRAM; driver 592.82, driver CUDA capability 13.1 |
| FFmpeg | No general-purpose FFmpeg found on PATH or in the targeted project/download locations. Playwright's cached FFmpeg is for browser tooling; not treated as a verified video-processing dependency. No installation in Step 1 |
| Browser | Reused existing Chromium build 1255; no browser download |
| Python packages | Missing FastAPI, Uvicorn, httpx, pytest and pip-audit installed in `.venv`, with transitive dependencies; many packages reused pip cache. `requirements.lock.txt` captures exact versions |
| Python installer | Project pip updated from 25.0.1 to 26.3 after advisory scan; global Python left untouched |
| Frontend packages | Project-local React 19.2.0, React DOM, Lucide, TypeScript, Vite 7.3.8, Playwright test runtime and formatter; exact lockfile committed |
| Patched dependency | Initial Vite 7.2.2 audit reported advisories; updated to patched 7.3.8 before completion |
| Models / paid services | None installed, downloaded, purchased or connected |

The regular sandbox blocks outbound package access and Windows asyncio's local socketpair. Installation, vulnerability queries, browser tests and socket-based integration tests ran with approved tool escalation. Tests use project-local temporary directories because the normal shared pytest temp directory had incompatible permissions. No account credentials were requested.

The GPU report is hardware/driver detection, not a verified CUDA inference or FFmpeg encoder benchmark. Existing Torch is recorded for possible reuse in a later step and has not been copied or modified. Cached model compatibility must be assessed against the eventual model choice in Step 2.
