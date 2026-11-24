# Step 2 design and verification boundaries

Extend the existing database with additive extension tables and a second migration. Preserve Step 1 APIs and demo jobs. Discovery jobs use the persistent queue; future processing handoffs use a separate durable candidate queue with no media executor in this milestone.

Verification boundaries follow the requested tests: normalized provider contracts and pagination; scoring function with explicit missing inputs; discovery/selection service against real SQLite; HTTP settings/permissions endpoints; real scheduler/worker execution and restart; browser controls and layouts. Existing Step 1 regression tests remain in the suite.

Synthetic metadata is deterministic for a supplied seed and UTC day. Some fictional creators own original synthetic fixtures with explicit fixture permission; other fictional creators remain unauthorized to exercise outreach. These records never represent real creator consent. Local files default to unknown rights until an operator documents authorization. External adapters accept injected mock transports only; no network access is possible through them in Step 2.

Conservative defaults: 30-minute discovery intervals, one worker, one provider page at a time, bounded pages/records/hash budget, five candidates per UTC day, creator/category diversity and resource reservations. Pause and emergency stop block discovery scheduling, worker claims, page persistence and candidate selection. Publishing remains disabled.
