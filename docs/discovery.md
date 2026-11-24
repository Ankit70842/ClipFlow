# Discovery providers, scoring and controls

Step 2 discovers **metadata** and prepares durable candidate handoffs. It does not download footage, decode media, transcribe, generate commentary, edit videos or publish anything.

## Providers and capabilities

The normalized contract is `backend/providers/models.py`: Creator, Clip, Page, MetadataProvider and safe provider errors. It supports paged creator discovery, creator metadata, recent-stream records, clip discovery and lookup, engagement, source availability and authorization status. `clips()` supplies candidates for ClipFlow's own ranking, rather than assuming provider order predicts virality. Unsupported recent-stream information is an empty tuple, documented as unavailable, not fabricated activity. Metric values may be null.

| Provider | Operational status | Data / authorization |
|---|---|---|
| Synthetic | Functional | 15 fictional creators and 72 clips per UTC day; deterministic seed/day/time; all rows explicitly synthetic |
| Local | Functional | Top-level files in `media/inbox/`, SHA-256 identity, optional sidecar metadata, no decoding or uploads; reuse rights start unknown |
| Creator submissions | Functional local inbox, disabled by default | Same safe local provider, separate `media/submissions/` directory and submission provenance; no web-upload endpoint or implicit authorization |
| Twitch | Offline fixture adapter | Official stream, clip and archived-video response shapes, cursor pagination, rate-limit response handling; no authenticated testing |
| YouTube | Offline fixture adapter | Channel search and video metadata/statistics response shapes; page tokens; ISO duration parsing; no authenticated testing |
| Kick | Offline fixture adapter | Official channel metadata and limited livestream fixture shapes. Clip discovery and cursor semantics remain unverified and fail closed |

External adapters accept an injected fixture transport only. Without one they fail before any HTTP request. They cannot be enabled through the dashboard or API in Step 2. A token that permits API access would not establish commercial reuse permission.

Official contracts were checked during development:

- Twitch Get Clips accepts provider selectors and returns clip metadata; [Get Clips reference](https://dev.twitch.tv/docs/api/reference/clips). Cursor and rate-limit handling follow [Twitch API concepts](https://dev.twitch.tv/docs/api/guide/). The fixture selector `fixture-category` is deliberately not a live category ID.
- YouTube video metadata/statistics come from [videos.list](https://developers.google.com/youtube/data/reference/rest/v3/videos/list); channel discovery follows [search.list](https://developers.google.com/youtube/data/reference/rest/v3/search/list). Search results are discovery inputs, not an authoritative recent-upload feed; a future authenticated provider must use the creator's uploads playlist for that purpose. Quota policies must be read again before implementing live polling.
- Kick's [documentation index](https://docs.kick.com/llms.txt) lists channel and livestream APIs; [Get Channels](https://docs.kick.com/apis/channels) supports broadcaster IDs or slugs. No unverified private clip endpoint or scraping fallback is implemented.

## Local inbox format

Put original or authorized test media in `media/inbox/`. Supported filename extensions: `.mp4`, `.mov`, `.mkv`, `.webm`. Extension recognition does **not** verify playable media or infer rights. No FFmpeg/model dependency is needed in this milestone.

An optional adjacent file named `example.mp4.clipflow.json` may provide:

```json
{
  "creator": "Original Creator",
  "title": "Original reaction moment",
  "category": "reactions",
  "language": "en",
  "duration": 35,
  "published_at": 1795564800
}
```

`published_at` is a UTC Unix timestamp. Optional `audience`, `views`, `likes` and `comments` are operator-supplied measurements; absent counters remain null, never file-size-derived views. Sidecars do not grant permission. Document rights through Streamers → Manage permission.

Inbox paths are relative to the project's `media/` directory; traversal outside it, symlinks and junction roots are rejected. Scans are non-recursive, capped at 10,000 recognized files / 20,000 entries and 512 MiB of new hash reads per scan. A single oversized file is rejected. Completed hashes are cached by path, size and nanosecond modification/creation timestamps. A changed file during hashing fails safely. Renames and duplicate file contents map to the same source identity. Removed files become unavailable after a completed inventory and block queued handoffs. A later executor must re-open and re-verify media immediately before processing; the Step 2 inventory is not a filesystem security guarantee against malicious software running as the same Windows user.

## Entertainment score

The default weights total 100. Every signal is bounded to [0,1], then weighted. Custom weights are normalized to a positive total. Scores are transparent heuristics, not trained predictions or income guarantees.

| Signal | Weight | Formula |
|---|---:|---|
| Views | 8 | clamp(log10(1 + views) / 6) |
| Growth velocity | 24 | clamp(log10(1 + views/hour) / 4) |
| Freshness | 14 | 2 ^ (−age_hours / 24) |
| Engagement | 12 | clamp(((available likes + available comments) / views) / 0.08) |
| Relative performance | 10 | clamp(log10(1 + views/audience) / log10(11)) |
| Duration | 8 | 1 for 15–60 seconds; otherwise clamp(1 − abs(duration − 37.5)/150) |
| Preferred category | 8 | 1 if preferred, else 0 |
| Source reliability | 6 | Explicit provider-assigned reliability |
| Metadata quality | 5 | Available publication time, duration, views and audience / 4 |
| Novelty | 5 | 1 − saturation |

Clamp means restrict to [0,1]. Missing signals contribute zero with the **same denominator**, reducing the displayed data coverage. With only likes or comments available, engagement is a measured lower bound using that counter; absent counters are not stored as zero. Zero/missing audience makes relative performance unavailable.

On first observation, velocity uses an explicitly labelled **lifetime average proxy** (`views / max(age_hours, 1)`). Once two measurements at least 60 seconds apart exist, it uses the nonnegative observed view delta per elapsed hour. Counter decreases do not produce negative scores. The explanation always identifies the basis. Saturation is the creator's count of previously processed handoffs divided by ten, capped at one. Duplicate polling itself does not lower entertainment scores.

An **emerging** trend flag requires age ≤24 hours, growth ≥1,000 views/hour and views ≥50% of creator audience, all with supplied inputs. This is a heuristic inference; the accompanying velocity basis still distinguishes observed deltas from first-observation proxies. Missing audience/age/velocity cannot establish this flag.

Worked, reproducible examples in [scoring-examples-step2.json](scoring-examples-step2.json) compare a 12,000-view, two-hour-old clip growing at 6,000 views/hour with a million-view, five-day-old clip growing at 40 views/hour. The first ranks higher despite having no engagement counters.

Creator-fit scores separately consider category preference (20%), short-form suitability (20%), activity recency (15%), audience (10%), posting frequency (10%), creator engagement growth (10%) and clip performance (15%). Missing inputs contribute zero. These scores discover potential creators; they never imply rights.

## Selection and permissions

Selection uses score-ordered category pools in rounds for diversity, then applies the threshold, category/language preferences, availability, required age/duration metadata, maximum age, saturation, creator/category caps and daily limit. Generated-video history and existing candidate tasks prevent reselection.

Candidates require current documented commercial and commentary rights for the creator, matching permission linkage, a permitted YouTube target, no revocation/expiry and no unresolved text restrictions. A permission limited to Instagram is stored but cannot enter this milestone's conservative YouTube-targeted handoff. Nonempty restrictions always block automatic selection for later manual interpretation; they are never silently ignored. Attribution requirements are carried in the rights record for the future executor. Publishing eligibility remains false regardless of score or permission state.

Rights states: unknown, permission required, permission requested, authorized, denied, expired, revoked. No provider can grant real creator permission. Five fictional synthetic creators have explicit original-fixture evidence so the autonomous demonstration can exercise selection; the remaining fictional creators stay unknown. Revoked/denied/requested fixture permissions are never restored by a repeat scan. Local and submitted media always start unknown.

Revocation updates the permission record, source links, candidate state and selection state in one transaction. Every selection checks current rights inside its write transaction. Expiry is checked at use and reconciled by the worker and read endpoints. The existing RightsGate now also checks creator status/platform/restrictions. There is no media executor that could bypass these checks in Step 2.

Outreach contains editable-by-copy draft text only. There is no send tool or endpoint. Public visibility of a creator or clip does not establish authorization.

## Scheduler, queue and resource limits

Start automation enables the scheduler and worker; Pause suspends new claims and discovery page persistence. An in-flight discovery aborts safely at its next boundary and becomes retryable. Resume continues. Emergency stop cancels active jobs and blocks scheduling/claims/page ingestion/selection; queued work stays durable. Explicit Start leaves emergency stop. A provider being disabled cancels its pending/running/retry jobs.

Discovery jobs are real persistent queue operations. The old Step 1 `kind` value is retained for schema compatibility; `operation=discovery` and `provider_id` control the separate dispatcher. Candidate tasks are a separate persistent handoff queue with no executor until Step 3; they are visible in Processing Queue.

One active discovery job per provider is enforced in SQLite. Scheduling and its next-run timestamp commit together. Provider cursors persist after pages; replay after an interrupted checkpoint is safe through identity constraints. Rate-limit cooldowns are not bypassed by Discover now or manual retry. Three automatic retries use exponential backoff from ten seconds; provider cooldowns can extend it. One provider's failure does not stop other queued providers. Failure logs expose safe error classes, not raw response bodies or credentials.

Conservative defaults: 30-minute polling, 100 items/page, 100 pages/run, five handoffs/UTC day, one per creator, two per category, score ≥45, age ≤72 hours, saturation <0.8, 1 GiB storage reservations, 1,800 seconds processing reservations and 1 GiB free disk reserve. Each candidate reserves at least 50 MiB and twice its known duration (minimum 60 seconds). Budgets currently cover all queued/processed handoffs, not a usage meter for media rendering. Raising limits never enables an executor.

Stored clip cap defaults to 10,000, configurable to 50,000. Creators cap at 10,000; duplicate identity history at 150,000; local hash cache at 20,000 entries. At capacity, new records stop entering instead of evicting duplicate history and rediscovering old media. Logs/events cap at 2,000, runs at 1,000, configuration audit at 200 and permission evidence at 100 revisions/creator. Terminal queue jobs are pruned when no retained log or generated video references them. No unbounded engagement time-series is collected: only current and baseline measurements are stored.

These limits favor safe private operation over infinite archival. There is no automatic storage migration or archive UI yet. Long-running installations need an explicit archive policy before increasing caps. Metadata-only discovery has no GPU work, model loading or media downloads.
