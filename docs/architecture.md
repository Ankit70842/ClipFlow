# ClipFlow foundation

Private Windows application. FastAPI serves a built React/TypeScript/Vite client on 127.0.0.1:8765. SQLite WAL holds business records and a durable single-worker queue. No external accounts or network providers are needed.

Public verification boundaries: HTTP API (validation, automation transitions, jobs, rights), queue service (claim/retry/recovery with a controlled clock), database migration service (fresh/repeated initialization and constraints), browser UI (navigation, controls, responsive layout), launcher CLI (checks, duplicate protection, startup and shutdown). These follow the tests requested in the project brief.

Automation starts idle. Pausing stops new claims; active demo jobs may finish while discovery stops at the next metadata boundary. Emergency stop atomically blocks claims and cancels active jobs; pending jobs stay durable. Starting again is an explicit operator action. Publishing stays disabled in Step 2 regardless of automation state. Demo and metadata-discovery operations execute; candidate handoffs have no executor.

Discovery providers, metadata ranking and persistent discovery schedules are implemented in Step 2. Highlight analysis, transcription, video processing, commentary, publishing and analytics ingestion remain interface-only. No footage download, model inference, video production or platform publishing is implemented. See docs/discovery.md for provider and scoring contracts.

Migration 002 adds provider/scheduler state, creator profiles, rights scopes, discovery metadata, duplicate identities, candidate tasks, run/event history and the local hash cache. Original Step 1 business tables and records remain intact. A queue operation discriminator preserves old demo jobs while routing discovery through its own handler. One active discovery job/provider is enforced in SQLite. Provider page cursors and next-run/backoff timestamps persist. Candidate reservations and permission checks commit in one transaction, with separate synthetic and real lanes.

All dates are UTC in storage. UUIDs identify records. Unique source IDs, content hashes, job idempotency keys and platform post identifiers prevent duplicates. Migrations are ordered SQL files applied transactionally and recorded in schema_migrations.
