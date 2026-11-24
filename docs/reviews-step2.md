# Step 2 bug and security review — 2026-11-25

Scope: additions since Step 1, existing security and queue boundaries, real SQLite/API/Windows processes, browser workflows, repository history and dependency advisories. All work is local-only. No personal credentials, unrelated project data or external accounts were read.

## Bug review

| Category | Review and evidence |
|---|---|
| AI code patterns | Operational providers separated from offline adapters and Step 3 interfaces; 36 Python tests and both browser suites exercise actual behavior |
| Error handling | Provider failures isolated, safe error classes persisted, bounded retry/backoff, interrupted pages replay idempotently |
| Data integrity | Additive migration tested from populated Step 1 schema; atomic queue scheduling, identity ledger and candidate reservations; permission revocation blocks tasks transactionally |
| Concurrency | One worker/provider at a time; unique active-provider job index; emergency-stop test interrupts a blocked provider response and verifies no ingestion; stale browser responses discarded |
| Resources | Connections/timers close; file hashing caches and budgets; finite record/history caps; no models or GPU processing |
| Contracts | Deterministic pagination, optional metrics, official response fixtures, explicit unsupported Kick clip capability; no hidden live network fallback |
| Performance | 3,000-record automated test and 5,000-record benchmark; paginated SQL filters and bounded category pools |
| Environment | Existing dependencies reused; launcher/process restart regression passes; both production build and socket-based tests run on Windows |
| Testing | Existing 16-test foundation coverage retained, extended to 36; original 18 browser checks and 11 new checks pass |
| Maintainability | Provider models, identity, storage, permissions, selection, settings/routes and UI panels separated into modules; guide documents formulas and limitations |

Resolved during implementation/verification:

- Wrapped permission select had an ambiguous label for browser/accessibility lookup. Added an explicit accessible name and verified actual permission status changes.
- Search icon overlapped the input text because a general input rule overrode its inset. Fixed and visually inspected desktop/mobile output.
- Old filter requests could arrive after a newer filter response. A request-generation check now discards stale responses and ignores unmounted workbench responses.
- Candidate availability originally survived removal of local source files. Complete local inventories now mark missing sources unavailable and block pending handoffs; regression test included.
- Failed discovery history needed the same pruning as successful history. Both paths now prune; general queue logging also bounds unreferenced terminal jobs.
- Canonical URL handling preserves unknown identity query parameters while dropping known tracking/credential parameters, avoiding accidental merging of distinct source URLs.
- Unknown publication time or duration now blocks automatic handoffs rather than treating missing metadata as proof of freshness/resource fit.

## Security review

| Category | Finding / status |
|---|---|
| Supply chain | No dependency additions/reinstalls. Current npm audit: zero vulnerabilities. pip-audit: no known vulnerabilities. pip check: no broken requirements |
| Secrets | Repository/history scan finds no known credential patterns; private DB/media/cache/secret ignores preserved; raw response bodies not logged |
| Auth/access | Existing single-user loopback trust boundary preserved; Host, Origin, mutation-header and disabled-public-docs regression tests pass |
| Input/injection | SQL values parameterized; filters and JSON settings bounded; no unsafe HTML rendering, shell execution or dynamic code execution |
| Configuration | External providers cannot be enabled; publishing disabled; telemetry disabled; restrictive headers retained |
| Infrastructure | No remote Git, cloud service, scraping/downloading endpoint, public listener or paid API |
| Security code quality | Rights checked inside candidate selection transaction; revocation/expiry and platform/restrictions rechecked by RightsGate; local hash and metadata caps |
| AI/agent threats | No model execution; metadata/sidecars are treated as data; future model/provider outputs must remain non-executable. No keys or accounts requested |
| CI/CD | No deployment, remote pipeline or permission changes; incremental local commits preserve earlier history |
| Governance | Written source/rights distinctions, draft-only outreach, safe defaults, bounded storage and explicit Step 3 acceptance requirements |

No unresolved Critical or High issue identified in this scope. Advisory outputs are preserved in npm-audit-step2.json and python-audit-step2.json. Pattern scans and tests are not an exhaustive penetration test.

## Remaining limitations / actions

- **Low — local user trust:** There is no multi-user authentication or protection from malware running as the same Windows user. Keep the app on loopback. Local inbox checks reject path escapes/symlinks/junctions but are not a hardened sandbox against adversarial filesystem replacement. A future executor must revalidate opened media/hash/rights before use.
- **Low — retention and caps:** Caps stop new metadata when reached instead of forgetting duplicate history. Add a deliberate archive workflow before increasing caps or running indefinitely. Files/DB remain unencrypted under Windows account protection.
- **Low — heuristic fit:** Scores are uncalibrated and use a labelled lifetime-average proxy before observed deltas exist. Missing metrics lower scores; this disadvantages local content without supplied metadata. Calibrate against actual authorized performance only in later milestones.
- **Low — provider completeness:** External adapters are fixture-only and have not been authenticated or load-tested. Kick clip/pagination support is unverified. Provider lookup availability is not a verified live-platform status guarantee.
- **Low — budgets:** Reservations estimate future storage/time, not actual encoding resources. Daily limits use UTC. Handoffs are persistent and do not execute in Step 2. New preference/budget settings apply to subsequent discovery/selection, while existing handoffs remain subject to rights and availability blocks.
- **Low — UI accessibility:** Panels are keyboard reachable with accessible form names, but modal focus trapping and a dedicated accessibility audit remain future improvements.
- **Info — test tooling:** Starlette emits the existing TestClient/httpx deprecation warning; all tests pass. Python dependencies are version-pinned but not wheel-hash locked, as recorded in Step 1.

No security policy, Windows account setting, existing runtime, model cache, driver, credential store or Git remote was changed.
