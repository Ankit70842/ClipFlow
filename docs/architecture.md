# ClipFlow foundation

Private Windows application. FastAPI serves a built React/TypeScript/Vite client on 127.0.0.1:8765. SQLite WAL holds business records and a durable single-worker queue. No external accounts or network providers are needed.

Public verification boundaries: HTTP API (validation, automation transitions, jobs, rights), queue service (claim/retry/recovery with a controlled clock), database migration service (fresh/repeated initialization and constraints), browser UI (navigation, controls, responsive layout), launcher CLI (checks, duplicate protection, startup and shutdown). These follow the tests requested in the project brief.

Automation starts idle. Pausing stops new claims and allows active work to finish. Emergency stop atomically blocks claims and cancels active jobs; pending jobs stay durable. Starting again is an explicit operator action. Publishing stays disabled in Step 1 regardless of automation state. Only harmless demonstration job types are accepted.

Future modules expose interfaces only: source providers, clip discovery, highlight analysis, transcription, video processing, commentary, publishing and analytics. No footage download, model inference, video production, scheduling or platform publishing is implemented in Step 1.

All dates are UTC in storage. UUIDs identify records. Unique source IDs, content hashes, job idempotency keys and platform post identifiers prevent duplicates. Migrations are ordered SQL files applied transactionally and recorded in schema_migrations.
