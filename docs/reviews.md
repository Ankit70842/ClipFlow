# Step 1 bug and security review — 2026-11-25

Scope: working tree and local commit history, native Windows launcher, SQLite queue/API, built React client, dependency advisories. No GitHub repository exists; remote branch protection and CI infrastructure do not apply. No user credential stores or unrelated personal conversation logs were read.

## Bug review

| Category | Result |
|---|---|
| AI code patterns | Public behavior tests exercise real SQLite, API and browser; placeholders explicitly labelled |
| Errors/resilience | Synthetic failures persist logs; bounded exponential retries; clear API/launcher errors |
| State/data integrity | Atomic claim/control/cancellation transactions; duplicate constraints; migrations rollback on failure |
| Concurrency | Competing claims tested; cancellation wins over late completion; OS lock prevents competing recovery |
| Resource lifecycle | DB connections close; browser timers cleaned up; launcher shutdown and crash lock-release tested |
| API contracts | Pydantic types/bounds, collection allowlist and bounded list pages; no external integrations |
| Performance | Indexed job readiness, bounded API responses, queue cap; media storage scan limitation below |
| Environment | Local dependency checks, compiled frontend build and Windows wrappers checked |
| Tests | Real browser, process and crash/restart tests; isolated temporary databases |
| Maintainability | Modular contracts, migration SQL, formatted TypeScript/CSS, architecture and operational docs |

Fixed during verification:

- **Medium: SQLite WAL storage race.** Overview previously checked file existence and then called stat again. A WAL checkpoint between the two calls caused an HTTP 500. Reproduced in a failing API regression test; fixed by reading metadata once and tolerating disappearing files. Browser suite subsequently passed without console errors.
- **Low: favicon request 404.** Added a local SVG favicon; verified by the browser console check.
- **Low: Ctrl+C exit traceback.** Uvicorn completed cleanup and then re-raised KeyboardInterrupt. Launcher handles the user interrupt and reports a clean exit.

## Security review

| Category | Result / boundary |
|---|---|
| Supply chain | Final npm audit: zero vulnerabilities; final pip-audit: no known vulnerabilities. Exact package versions locked. Initial Vite and project pip advisories resolved |
| Secrets | No credentials used; ignored private data/media/secret patterns; value-redacting repository/history scan in scripts/scan_security.py |
| Auth/access | Local single-user trust boundary; loopback only, Host check, exact Origin check, custom mutation header, no cross-origin sharing |
| Input/injection | Parameterized SQL values; table names only from fixed allowlist; no user-supplied shell commands, downloads, paths or HTML injection |
| Configuration | Publishing disabled; API docs disabled; restrictive CSP/frame/content-type/referrer headers; FastAPI telemetry explicitly disabled |
| Infrastructure | No cloud services, database listeners, containers, public deployment or remote Git configured |
| Security code quality | UUIDs for record IDs; OS-held locks; atomic state mutations; no secrets in job payloads/log messages |
| AI/agent threats | No model execution or untrusted prompt execution; provider/model interfaces require treating outputs as data. No secret files or account credentials needed for this work |
| CI/CD | No remote pipeline or publishing; all Git commits local |
| Governance | Content-rights gate and disabled publishing; docs record backup, threat boundary and next-step requirements |

No unresolved Critical or High issue found within this scope. This is a scoped implementation review, not a penetration test or assurance against all local threats.

## Remaining limitations and suggested next actions

- **Low / local trust:** Same-machine processes can call the API with the custom header. The app has no multi-user auth. Keep loopback binding; add authenticated sessions before any future multi-user or remote use.
- **Low / volume:** Storage usage traverses future media files every overview request. With a large library, replace this with cached accounting updated by media writes; add retention/archive policies for durable jobs and logs.
- **Low / dependencies:** Python versions are pinned but not hash-locked. Add generated wheel hashes before distributing an installer. Re-run advisory scans before future releases.
- **Low / test warning:** Installed Starlette warns that TestClient's httpx backend is deprecated. Tests pass. Migrate the test transport to httpx2 when deliberately updating that dependency set.
- **Info / interfaces:** Real providers, native Windows secret adapter, FFmpeg integration and AI models need implementation and security validation in later steps. There is no footage-ingestion or publishing endpoint to bypass the rights gate in Step 1.
- **Info / OS privacy:** SQLite is not encrypted; privacy relies on Windows account permissions and device security. Back up sensitive future data appropriately.

The review did not change global agent policy, GitHub settings, Windows credentials, existing Python environments, GPU drivers or unrelated projects.
