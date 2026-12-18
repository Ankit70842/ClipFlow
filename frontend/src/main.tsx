import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  ArrowUpRight,
  CalendarDays,
  Check,
  CircleHelp,
  Clapperboard,
  Clock3,
  Database,
  Film,
  HardDrive,
  LayoutDashboard,
  ListVideo,
  Menu,
  Play,
  Plus,
  Radio,
  RefreshCw,
  Settings,
  ShieldCheck,
  Square,
  Terminal,
  Users,
  WandSparkles,
  X,
  Zap,
  Pause,
  AlertTriangle,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import "./style.css";
import { DiscoveryWorkbench } from "./discovery/Workbench";
import { DiscoverySettings } from "./discovery/Settings";
import { FutureCandidates } from "./discovery/Candidates";
import { GenerationStudio } from "./generation/Studio";
import { OriginalStudio } from "./generation/OriginalStudio";
import { BusinessBoard } from "./business/Board";
import { YouTubeConnection,YouTubeReports,AttentionStrip } from "./business/YouTube";

const pages: [string, LucideIcon][] = [
  ["Overview", LayoutDashboard],
  ["Streamers", Users],
  ["Discovered Clips", Clapperboard],
  ["Processing Queue", ListVideo],
  ["Generated Videos", Film],
  ["Original Studio", WandSparkles],
  ["Distribution", Radio],
  ["Campaigns", Clapperboard],
  ["Action Required", Check],
  ["Earnings", Activity],
  ["Account Setup", ShieldCheck],
  ["YouTube", Play],
  ["Publishing Calendar", CalendarDays],
  ["Analytics", Activity],
  ["Automation", Zap],
  ["Settings", Settings],
  ["System Logs", Terminal],
];
type Job = {
  display_operation?: string;
  campaign_name?: string;
  progress?: {stage?: string};
  received_bytes?: number;
  expected_bytes?: number;
  operation?: string;
  provider_id?: string;
  id: string;
  kind: string;
  status: string;
  attempts: number;
  max_retries: number;
  created_at: string;
  last_error: string | null;
};
type Log = { id: string; message: string; level: string; created_at: string };
type Overview = {
  automation: { state: string };
  counts: Record<string, number>;
  storage_bytes: number;
  free_bytes: number;
  activity: Log[];
};
type Health = {
  production: boolean;
  database_name: string;
  database: string;
  worker: string;
  ffmpeg: string;
  publishing: string;
};
async function api<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(
    "/api/" + path,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-ClipFlow-Request": "1",
          },
          body: JSON.stringify(body),
        },
  );
  if (!response.ok) {
    const error = await response
      .json()
      .catch(() => ({ detail: "Server unavailable" }));
    throw new Error(
      typeof error.detail === "string"
        ? error.detail
        : `Request rejected (${response.status})`,
    );
  }
  return response.json();
}
const pretty = (s: string) =>
  s.replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());
const bytes = (n: number) =>
  n > 1073741824
    ? `${(n / 1073741824).toFixed(1)} GB`
    : `${(n / 1048576).toFixed(1)} MB`;
const sampleJobs: Job[] = [
  {
    id: "demo-01",
    kind: "demo_success",
    status: "completed",
    attempts: 1,
    max_retries: 2,
    created_at: "2026-11-25T10:00:00Z",
    last_error: null,
  },
  {
    id: "demo-02",
    kind: "demo_fail_once",
    status: "retry_scheduled",
    attempts: 1,
    max_retries: 2,
    created_at: "2026-11-25T10:01:00Z",
    last_error: "Synthetic demonstration failure",
  },
  {
    id: "demo-03",
    kind: "demo_success",
    status: "pending",
    attempts: 0,
    max_retries: 2,
    created_at: "2026-11-25T10:02:00Z",
    last_error: null,
  },
];

function App() {
  const [page, setPage] = useState(
    decodeURIComponent(location.hash.slice(1)) || "Overview",
  );
  const [overview, setOverview] = useState<Overview | null>(null),
    [health, setHealth] = useState<Health | null>(null),
    [jobs, setJobs] = useState<Job[]>([]);
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false),
    [demo, setDemo] = useState(false),
    [mobile, setMobile] = useState(false),
    [confirm, setConfirm] = useState(false);
  async function refresh() {
    try {
      const [o, h, j] = await Promise.all([
        api<Overview>("overview"),
        api<Health>("health"),
        api<Job[]>("jobs"),
      ]);
      setOverview(o);
      setHealth(h);
      setJobs(j);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), 2000);
    const hash = () =>
      setPage(
        pages.some(([p]) => p === decodeURIComponent(location.hash.slice(1)))
          ? decodeURIComponent(location.hash.slice(1))
          : "Overview",
      );
    addEventListener("hashchange", hash);
    return () => {
      clearInterval(timer);
      removeEventListener("hashchange", hash);
    };
  }, []);
  async function action(path: string, body: unknown = {}) {
    setBusy(true);
    try {
      await api(path, body);
      setNotice("Change saved");
      await refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  function nav(name: string) {
    location.hash = encodeURIComponent(name);
    setPage(name);
    setMobile(false);
  }
  const state = overview?.automation.state || "idle";
  const count = overview?.counts || {};
  const displayJobs = demo ? sampleJobs : jobs;
  const metrics: [string, number, string, LucideIcon][] = [
    [
      "Clips discovered",
      demo ? 128 : count.source_clips || 0,
      "Ready for review",
      Clapperboard,
    ],
    [
      "Videos generated",
      demo ? 24 : count.generated_videos || 0,
      "Original commentary",
      Film,
    ],
    [
      "Scheduled uploads",
      demo ? 8 : count.scheduled_posts || 0,
      "Publishing disabled",
      CalendarDays,
    ],
    [
      "Published videos",
      demo ? 16 : count.published_posts || 0,
      "Across your channels",
      ArrowUpRight,
    ],
  ];
  const primary =
    state === "paused" ? "resume" : state === "running" ? "pause" : "start";
  const controls = (
    <div className="controls">
      <button
        disabled={busy || !overview}
        onClick={() => void action("automation/" + primary)}
      >
        {state === "running" ? <Pause size={16} /> : <Play size={16} />}{" "}
        {pretty(primary)} automation
      </button>
      <button
        className="danger"
        disabled={busy || !overview}
        onClick={() => setConfirm(true)}
      >
        <Square size={14} /> Emergency stop
      </button>
    </div>
  );
  const queueTable = (
    <div className="table-scroll">
      <table>
        <thead>
          <tr>
            <th>Job</th>
            <th>Status</th>
            <th>Attempts</th>
            <th>Created</th>
            <th>Action</th>
          </tr>
        </thead>
        <tbody>
          {displayJobs.slice(0, page === "Overview" ? 4 : 100).map((j) => (
            <tr key={j.id}>
              <td>
                <span className="job-icon">
                  <WandSparkles size={17} />
                </span>
                <span>
                  <strong>
                    {j.display_operation === "platform_audio"
                      ? "Audio delivery copy"
                      : j.display_operation === "creative_research"
                      ? "Creative research"
                      : j.display_operation === "download"
                      ? "Asset download"
                      : j.display_operation === "original"
                      ? "Original video · " + j.campaign_name
                      : j.display_operation === "render"
                      ? "Video render · " + j.campaign_name
                      : j.operation === "discovery"
                        ? "Discovery · " + j.provider_id
                        : pretty(j.kind)}
                  </strong>
                  <small>
                    {j.id.slice(0, 8)} ·{" "}
                    {j.display_operation === "platform_audio" || j.display_operation === "creative_research"
                      ? (j.progress?.stage || "Runs independently in the background")
                      : j.display_operation === "download"
                      ? `${Math.round(100 * (j.received_bytes || 0) / (j.expected_bytes || 1))}% · resumes from saved bytes`
                      : j.display_operation === "original"
                      ? "Background generation · progress in Original Studio"
                      : j.display_operation === "render"
                      ? "Campaign media generation"
                      : j.operation === "discovery"
                        ? "Metadata only"
                        : "Harmless test"}
                  </small>
                </span>
              </td>
              <td>
                <span className={"badge " + j.status}>{pretty(j.status)}</span>
              </td>
              <td>
                {j.attempts} / {j.max_retries + 1}
              </td>
              <td>
                {new Date(j.created_at).toLocaleTimeString([], {
                  hour: "2-digit",
                  minute: "2-digit",
                })}
              </td>
              <td>
                {!demo &&
                ["pending", "running", "retry_scheduled"].includes(j.status) ? (
                  <button
                    className="text-button"
                    disabled={busy}
                    onClick={() => void action(`jobs/${j.id}/cancel`)}
                  >
                    Cancel
                  </button>
                ) : (
                  <span className="muted">—</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {!displayJobs.length && (
        <div className="empty">
          <ListVideo size={28} />
          <strong>Your queue is clear</strong>
          <p>Import an authorized campaign source to begin processing.</p>
        </div>
      )}
    </div>
  );
  return (
    <div className="app">
      <aside className={mobile ? "sidebar open" : "sidebar"}>
        <a className="brand" href="#Overview" onClick={() => nav("Overview")}>
          <span className="brand-icon">
            <Clapperboard size={23} />
          </span>
          ClipFlow<span className="version">STUDIO</span>
        </a>
        <div className="workspace">
          <span className="avatar">A</span>
          <div>
            Private workspace<small>Local environment</small>
          </div>
          <ShieldCheck size={15} />
        </div>
        <div className="nav-label">WORKSPACE</div>
        <nav>
          {pages.map(([name, Icon], i) => (
            <React.Fragment key={name}>
              {i === 7 && <div className="nav-label second">MANAGE</div>}
              <a
                href={"#" + encodeURIComponent(name)}
                aria-current={page === name ? "page" : undefined}
                onClick={() => nav(name)}
              >
                <Icon size={18} />
                {name}
                {name === "Processing Queue" && !!count.active_jobs && (
                  <span className="nav-count">{count.active_jobs}</span>
                )}
              </a>
            </React.Fragment>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <ShieldCheck size={18} />
          <div>
            Private by design<small>Private-first YouTube</small>
          </div>
        </div>
        <div className="sidebar-footer">
          ClipFlow <span>Discovery · v0.2</span>
        </div>
      </aside>
      <div className="body">
        <header>
          <div className="breadcrumbs">
            <button
              className="icon-button mobile-toggle"
              aria-label="Open navigation"
              onClick={() => setMobile(!mobile)}
            >
              <Menu size={20} />
            </button>
            <span>Workspace</span>
            <span>/</span>
            <strong>{page}</strong>
          </div>
          <div className="header-right">
            <span className="local-label">
              <span className="dot" /> Local only
            </span>
            <button
              className="icon-button"
              aria-label="View settings"
              onClick={() => nav("Settings")}
            >
              <Settings size={18} />
            </button>
            <span className="avatar small">A</span>
          </div>
        </header>
        <main>
          <div className="page-heading">
            <div>
              <div className="eyebrow">YOUR CONTENT OPERATIONS</div>
              <h1>{page}</h1>
              <p>
                {page === "Overview"
                  ? "A clear view of your content pipeline. Everything, in one place."
                  : "Manage your " +
                    page.toLowerCase() +
                    " in your private workspace."}
              </p>
            </div>
            <button className="secondary" onClick={() => void refresh()}>
              <RefreshCw size={15} /> Refresh
            </button>
          </div>
          {error && (
            <div className="error" role="alert">
              {error}
              <button onClick={() => setError("")} aria-label="Dismiss error">
                <X size={16} />
              </button>
            </div>
          )}
          {notice && (
            <div className="notice" role="status">
              <Check size={16} />
              {notice}
              <button
                onClick={() => setNotice("")}
                aria-label="Dismiss notification"
              >
                <X size={16} />
              </button>
            </div>
          )}
          <div className="foundation-note">
            <ShieldCheck size={17} />
            <span>
              <strong>{health?.production?'Production workspace':'Local workspace'}</strong> · {health?.database_name||'Connecting'} · YouTube uploads start private; public posting requires explicit approval.
            </span>
            <label hidden={health?.production!==false}>
              <input
                type="checkbox"
                checked={demo}
                onChange={(e) => setDemo(e.target.checked)}
              />{" "}
              Synthetic demo view
            </label>
          </div>
          <AttentionStrip/>
          {demo && (
            <div className="demo-banner">
              Synthetic demonstration data · Sample metrics and rows are
              illustrative. Automation controls always affect the real local
              queue.
            </div>
          )}
          {(page === "Overview" || page === "Automation") && (
            <section className="automation-panel">
              <div className="automation-icon">
                <Zap size={23} />
              </div>
              <div className="automation-copy">
                <div className="inline">
                  <h2>Automation</h2>
                  <span className={"badge " + state}>{pretty(state)}</span>
                </div>
                <p>
                  {state === "running"
                    ? "Your local discovery and demonstration worker is running."
                    : state === "emergency_stopped"
                      ? "Emergency stop is active. No new jobs can start."
                      : state === "paused"
                        ? "New jobs are paused. Active work can finish."
                        : "Ready when you are. Start discovery and local demonstration jobs."}
                </p>
              </div>
              {controls}
            </section>
          )}
          {page === "Overview" && (
            <>
              <div className="discovery-stats overview-discovery">
                <span>
                  <strong>{count.discovered_creators || 0}</strong> creators
                  discovered
                </span>
                <span>
                  <strong>{count.queued_candidates || 0}</strong> candidate
                  handoffs
                </span>
                <span>
                  <strong>{count.rights_blocked || 0}</strong> creators need
                  permission
                </span>
                <button
                  className="text-button"
                  onClick={() => nav("Discovered Clips")}
                >
                  Open discovery
                </button>
              </div>
              <section className="metrics">
                {metrics.map(([label, value, caption, Icon]) => (
                  <article className="metric" key={label}>
                    <div>
                      <span>{label}</span>
                      <Icon size={18} />
                    </div>
                    <strong>{value.toLocaleString()}</strong>
                    <small>{caption}</small>
                  </article>
                ))}
              </section>
              <div className="main-grid">
                <section className="panel queue-panel">
                  <div className="panel-heading">
                    <div>
                      <h2>
                        Processing queue{" "}
                        <span className="count">{displayJobs.length}</span>
                      </h2>
                      <p>Your latest local processing jobs</p>
                    </div>
                    <button
                      className="text-button"
                      onClick={() => nav("Processing Queue")}
                    >
                      View queue
                    </button>
                  </div>
                  {queueTable}
                  <div className="panel-footer">
                    <span>
                      <ShieldCheck size={14} /> Authorized source processing
                    </span>
                    <button
                      className="text-button"
                      disabled={busy || !overview}
                      hidden={health?.production!==false}
                      onClick={() =>
                        void action("jobs", { kind: "demo_success" })
                      }
                    >
                      <Plus size={15} /> Run demo job
                    </button>
                  </div>
                </section>
                <section className="panel health-panel">
                  <div className="panel-heading">
                    <h2>System health</h2>
                    <span className="badge completed">
                      {health?.database === "ok" ? "Healthy" : "Connecting"}
                    </span>
                  </div>
                  <div className="health-row">
                    <Database size={18} />
                    <span>Database</span>
                    <strong>
                      {health?.database === "ok" ? "Connected" : "Checking"}
                    </strong>
                  </div>
                  <div className="health-row">
                    <Activity size={18} />
                    <span>Background worker</span>
                    <strong>
                      {health ? pretty(health.worker) : "Checking"}
                    </strong>
                  </div>
                  <div className="health-row">
                    <Film size={18} />
                    <span>FFmpeg</span>
                    <strong className="muted">
                      {health ? pretty(health.ffmpeg) : "Checking"}
                    </strong>
                  </div>
                  <div className="health-row">
                    <Radio size={18} />
                    <span>Publishing</span>
                    <strong className="muted">Disabled</strong>
                  </div>
                  <div className="storage">
                    <div>
                      <span>
                        <HardDrive size={16} /> Local storage
                      </span>
                      <strong>{bytes(overview?.storage_bytes || 0)}</strong>
                    </div>
                    <progress
                      value={overview?.storage_bytes || 0}
                      max={
                        (overview?.storage_bytes || 0) +
                        (overview?.free_bytes || 1)
                      }
                    />
                    <small>
                      {bytes(overview?.free_bytes || 0)} available · Database
                      and media
                    </small>
                  </div>
                </section>
              </div>
              <div className="bottom-grid">
                <section className="panel">
                  <div className="panel-heading">
                    <h2>Recent activity</h2>
                    <button
                      className="text-button"
                      onClick={() => nav("System Logs")}
                    >
                      View logs
                    </button>
                  </div>
                  <div className="activity-list">
                    {overview?.activity.length ? (
                      overview.activity.slice(0, 4).map((log) => (
                        <div className="activity-row" key={log.id}>
                          <span className={"activity-symbol " + log.level}>
                            {log.level === "error" ? (
                              <AlertTriangle size={16} />
                            ) : (
                              <Check size={16} />
                            )}
                          </span>
                          <div>
                            <strong>{log.message}</strong>
                            <small>
                              {new Date(log.created_at).toLocaleString()}
                            </small>
                          </div>
                        </div>
                      ))
                    ) : (
                      <div className="empty compact">
                        <Clock3 size={22} />
                        <p>
                          No activity yet. Your next action will appear here.
                        </p>
                      </div>
                    )}
                  </div>
                </section>
                <section className="panel readiness">
                  <span className="readiness-icon">
                    <ShieldCheck size={24} />
                  </span>
                  <h2>Built on permission</h2>
                  <p>
                    Document commercial reuse rights before real footage enters
                    your pipeline. Original commentary comes first.
                  </p>
                  <button
                    className="text-button"
                    onClick={() => nav("Streamers")}
                  >
                    Review content permissions
                  </button>
                  <div className="readiness-footer">
                    <span>
                      <Check size={14} /> Local processing
                    </span>
                    <span>
                      <Check size={14} /> No accounts required
                    </span>
                  </div>
                </section>
              </div>
              <div className="overview-footer">
                <span>
                  <span className="dot" /> Connected to local workspace
                </span>
                <span>
                  {count.failed_jobs || 0} failed jobs · Step 2 discovery
                </span>
              </div>
            </>
          )}
          {page === "Processing Queue" && (
            <section className="panel">
              <div className="panel-heading">
                <div>
                  <h2>Persistent jobs</h2>
                  <p>
                    Retries and state survive restarts. Showing latest 100 jobs.
                  </p>
                </div>
                <div className="controls">
                  <button
                    className="secondary"
                    disabled={busy}
                    onClick={() => void action("jobs/retry-failed")}
                  >
                    Retry failed jobs
                  </button>
                  <button
                    hidden={health?.production!==false}
                    disabled={busy}
                    onClick={() =>
                      void action("jobs", { kind: "demo_success" })
                    }
                  >
                    <Plus size={16} /> Run demo job
                  </button>
                  <button
                    className="secondary"
                    hidden={health?.production!==false}
                    disabled={busy}
                    onClick={() =>
                      void action("jobs", {
                        kind: "demo_fail_once",
                        retry_delay: 5,
                      })
                    }
                  >
                    Test retry
                  </button>
                </div>
              </div>
              {queueTable}
            </section>
          )}
          {page === "Automation" && (
            <section className="panel padded">
              <h2>Worker behavior</h2>
              <p>
                Start enables local job claims. Pause stops new claims and
                discovery at its next metadata boundary; active demo jobs can
                finish. Resume continues paused work. Emergency stop cancels
                running jobs and blocks discovery and processing. Queued jobs
                stay saved.
              </p>
              <button
                className="secondary"
                disabled={busy}
                onClick={() => void action("jobs/retry-failed")}
              >
                <RefreshCw size={16} /> Retry failed jobs
              </button>
              <hr />
              <h2>Publishing stays disabled</h2>
              <p>
                Discovery schedules run for enabled synthetic and local
                providers. Platform publishing integrations remain disabled.
              </p>
            </section>
          )}
          {page === "Settings" && (
            <section className="panel padded">
              <h2>Local environment</h2>
              <dl>
                <dt>Application</dt>
                <dd>ClipFlow · Business automation milestone</dd>
                <dt>Connection</dt>
                <dd>Loopback only · {location.origin}</dd>
                <dt>Database</dt>
                <dd>SQLite · {health?.database || "Checking"}</dd>
                <dt>FFmpeg</dt>
                <dd>{health?.ffmpeg || "Checking"}</dd>
                <dt>Credential storage</dt>
                <dd>
                  Windows user-bound DPAPI · OAuth preparation only
                </dd>
                <dt>Publishing accounts</dt>
                <dd>None connected · Publishing disabled</dd>
              </dl>
              <p>
                Queue limits: 1,000 active jobs, one worker, at most five
                automatic retries per job. No models or external APIs are
                required.
              </p>
            </section>
          )}
          {page === "System Logs" && <Logs />}
          {page === "Generated Videos" && <GenerationStudio />}
          {page === "Original Studio" && <OriginalStudio />}
          {page === "Distribution" && <OriginalStudio distribution />}
          {["Campaigns","Action Required","Earnings","Account Setup"].includes(page)&&<BusinessBoard key={page} page={page}/>}
          {page==="YouTube"&&<YouTubeConnection/>}
          {page==="Analytics"&&<YouTubeReports/>}
          {page==="Publishing Calendar"&&<YouTubeReports calendar/>}
          {page === "Processing Queue" && <FutureCandidates />}
          {page === "Settings" && <DiscoverySettings />}
          {["Streamers", "Discovered Clips"].includes(page) && (
            <DiscoveryWorkbench key={page} page={page} />
          )}
          {![
            "Overview",
            "Processing Queue",
            "Automation",
            "Settings",
            "System Logs",
            "Streamers",
            "Discovered Clips",
            "Generated Videos",
            "Original Studio","Distribution",
            "Campaigns","Action Required","Earnings","Account Setup",
            "YouTube",
            "Analytics","Publishing Calendar",
          ].includes(page) && <Collection page={page} demo={demo} />}
          <footer className="main-footer">
            ClipFlow Studio{" "}
            <span>Private workspace · Your content, under your control.</span>
            <CircleHelp size={15} />
          </footer>
        </main>
      </div>
      {confirm && (
        <div className="modal-backdrop">
          <div
            className="modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="stop-title"
          >
            <AlertTriangle size={26} />
            <h2 id="stop-title">Emergency stop automation?</h2>
            <p>
              This cancels running jobs and prevents new processing. Queued jobs
              remain saved. Publishing is already disabled.
            </p>
            <div className="controls">
              <button
                autoFocus
                className="secondary"
                onClick={() => setConfirm(false)}
              >
                Keep current state
              </button>
              <button
                className="danger"
                onClick={() => {
                  setConfirm(false);
                  void action("automation/emergency_stop");
                }}
              >
                Confirm emergency stop
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

const collections: Record<string, [string, string, string]> = {
  Streamers: [
    "streamers",
    "No streamers connected",
    "Source providers and permission entry will be added in a later step. No footage is being accessed.",
  ],
  "Discovered Clips": [
    "source_clips",
    "No clips discovered",
    "Discovery is not implemented. Only footage with documented commercial reuse rights will be eligible.",
  ],
  "Generated Videos": [
    "generated_videos",
    "No generated videos",
    "Rendering, transcription and original commentary generation are future modules.",
  ],
  "Publishing Calendar": [
    "scheduled_posts",
    "Nothing scheduled",
    "Publishing schedules and platform publishing are disabled in Step 2.",
  ],
  Analytics: [
    "analytics_snapshots",
    "No performance data",
    "Analytics collection will be available after authorized publishing integrations are implemented.",
  ],
};
function Collection({ page, demo }: { page: string; demo: boolean }) {
  const [rows, setRows] = useState<Record<string, unknown>[]>([]),
    [error, setError] = useState("");
  const config = collections[page];
  useEffect(() => {
    let alive = true;
    setRows([]);
    setError("");
    if (config)
      void api<Record<string, unknown>[]>("records/" + config[0])
        .then((r) => {
          if (alive) setRows(r);
        })
        .catch((e) => {
          if (alive) setError(e.message);
        });
    return () => {
      alive = false;
    };
  }, [page]);
  if (!config) return null;
  return (
    <section className="panel padded">
      <div className="panel-heading">
        <h2>{page}</h2>
        <span className="badge">
          {demo ? "Synthetic demonstration" : "Live workspace"}
        </span>
      </div>
      {error ? (
        <p role="alert">{error}</p>
      ) : demo ? (
        <div className="sample-card">
          <span className="sample-icon">
            <Clapperboard size={26} />
          </span>
          <div>
            <strong>
              {page === "Streamers"
                ? "Demo Creator · Synthetic"
                : page === "Analytics"
                  ? "Sample performance · 12,480 views"
                  : page === "Publishing Calendar"
                    ? "Sample draft · Unscheduled"
                    : "Original sample · Synthetic content"}
            </strong>
            <p>
              Illustrative preview only. No media, account, permissions or
              scheduled post is created.
            </p>
          </div>
          <span className="badge">DEMO</span>
        </div>
      ) : rows.length ? (
        <pre>{JSON.stringify(rows, null, 2)}</pre>
      ) : (
        <div className="empty large">
          <Clapperboard size={36} />
          <h2>{config[1]}</h2>
          <p>{config[2]}</p>
          <span className="badge">Future module · Prepared interface</span>
        </div>
      )}
    </section>
  );
}
function Logs() {
  const [logs, setLogs] = useState<Log[]>([]),
    [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    const load = () =>
      void api<Log[]>("records/error_logs")
        .then((r) => {
          if (alive) {
            setLogs(r);
            setError("");
          }
        })
        .catch((e) => {
          if (alive) setError(e.message);
        });
    load();
    const t = setInterval(load, 2000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);
  return (
    <section className="panel padded">
      <h2>System activity</h2>
      <p>
        Latest 100 persisted events. Provider failures use safe error codes;
        credentials and raw provider responses are not logged.
      </p>
      {error && <p role="alert">{error}</p>}
      {logs.map((l) => (
        <div className="log-row" key={l.id}>
          <time>{new Date(l.created_at).toLocaleString()}</time>
          <span
            className={
              "badge " + (l.level === "error" ? "failed" : "completed")
            }
          >
            {l.level}
          </span>
          <span>{l.message}</span>
        </div>
      ))}
      {!logs.length && <p className="muted">No events recorded.</p>}
    </section>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
