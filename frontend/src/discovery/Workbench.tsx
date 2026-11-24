import { useEffect, useState, useRef } from "react";
import {
  Search,
  RefreshCw,
  Play,
  ShieldCheck,
  Clapperboard,
} from "lucide-react";
import {
  categories,
  ClipRow,
  CreatorRow,
  DiscoveryStatus,
  label,
  metric,
  request,
  rightsStatuses,
} from "./api";
import { PermissionEditor } from "./Permissions";
import { DiscoverySettings } from "./Settings";
import { Providers } from "./Providers";
import "./style.css";
type List<T> = { items: T[]; total: number };
type Draft = {
  id: string;
  display_name: string;
  provenance: string;
  status: string;
  draft: string;
  sent: boolean;
};

export function DiscoveryWorkbench({ page }: { page: string }) {
  const generation = useRef(0);
  const creators = page === "Streamers";
  const [tab, setTab] = useState("results"),
    [status, setStatus] = useState<DiscoveryStatus | null>(null),
    [rows, setRows] = useState<(CreatorRow | ClipRow)[]>([]),
    [total, setTotal] = useState(0),
    [offset, setOffset] = useState(0),
    [search, setSearch] = useState(""),
    [category, setCategory] = useState(""),
    [language, setLanguage] = useState(""),
    [rights, setRights] = useState(""),
    [source, setSource] = useState(""),
    [selection, setSelection] = useState(""),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false),
    [edit, setEdit] = useState<CreatorRow | null>(null),
    [detail, setDetail] = useState<ClipRow | null>(null),
    [drafts, setDrafts] = useState<Draft[]>([]);
  async function reload() {
    const token = ++generation.current;
    const params = new URLSearchParams({
      limit: "25",
      offset: String(offset),
      search,
      category,
      language,
      rights,
      ...(!creators ? { provider: source, selection } : {}),
    });
    try {
      const [s, list] = await Promise.all([
        request<DiscoveryStatus>("discovery/status"),
        request<List<CreatorRow | ClipRow>>(
          "discovery/" + (creators ? "creators" : "clips") + "?" + params,
        ),
      ]);
      if (token !== generation.current) return;
      setStatus(s);
      setRows(list.items);
      setTotal(list.total);
    } catch (e) {
      if (token === generation.current) setError((e as Error).message);
    }
  }
  useEffect(() => {
    setOffset(0);
    setDetail(null);
    setEdit(null);
  }, [page, search, category, language, rights, source, selection]);
  useEffect(() => {
    let alive = true;
    const load = async () => {
      if (alive) await reload();
    };
    void load();
    const timer = setInterval(() => void load(), 2500);
    return () => {
      alive = false;
      generation.current++;
      clearInterval(timer);
    };
  }, [page, offset, search, category, language, rights, source, selection]);
  useEffect(() => {
    if (tab === "outreach")
      void request<Draft[]>("discovery/outreach")
        .then(setDrafts)
        .catch((e) => setError(e.message));
  }, [tab]);
  async function action(path: string) {
    setBusy(true);
    try {
      await request(path, {});
      setNotice(
        "Request saved. Discovery runs automatically in the background.",
      );
      setError("");
      await reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const automation = status?.automation;
  return (
    <div className="discovery-workbench">
      {error && (
        <div className="error" role="alert">
          {error}
          <button
            className="icon-button"
            onClick={() => setError("")}
            aria-label="Dismiss discovery error"
          >
            ×
          </button>
        </div>
      )}
      {notice && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}
      <div className="discovery-toolbar">
        <div>
          <h2>{creators ? "Creator discovery" : "Trending clip rankings"}</h2>
          <p>
            Automatic discovery · Rights are verified separately from
            entertainment scores.
          </p>
        </div>
        <div className="controls">
          {automation !== "running" && (
            <button
              disabled={busy || !status}
              className="secondary"
              onClick={() =>
                void action(
                  "automation/" +
                    (automation === "paused" ? "resume" : "start"),
                )
              }
            >
              <Play size={15} />
              {automation === "paused" ? "Resume" : "Start"} discovery
              automation
            </button>
          )}
          <button
            disabled={busy || automation !== "running"}
            onClick={() => void action("discovery/now")}
          >
            <RefreshCw size={16} /> Discover now
          </button>
        </div>
      </div>
      <div className="discovery-stats">
        <span>
          <strong>{status?.counts.creator_profiles || 0}</strong> discovered
          creators
        </span>
        <span>
          <strong>{status?.counts.discovered_metadata || 0}</strong> clips
          ranked
        </span>
        <span>
          <strong>{status?.counts.candidate_tasks || 0}</strong> future
          processing handoffs
        </span>
        <span>
          <ShieldCheck size={15} /> Publishing disabled
        </span>
      </div>
      <div
        className="discovery-tabs"
        role="tablist"
        aria-label="Discovery views"
      >
        {[
          ["results", creators ? "Creators" : "Rankings"],
          ["providers", "Providers & history"],
          ["outreach", "Outreach drafts"],
          ["settings", "Discovery settings"],
        ].map(([value, text]) => (
          <button
            key={value}
            role="tab"
            aria-selected={tab === value}
            className={tab === value ? "selected" : "secondary"}
            onClick={() => setTab(value)}
          >
            {text}
          </button>
        ))}
      </div>
      {tab === "results" && (
        <section className="panel">
          <div className="discovery-filters">
            <label className="search-filter">
              <Search size={16} />
              <input
                aria-label="Search discovery"
                placeholder={
                  creators ? "Search creators" : "Search clips or creators"
                }
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </label>
            <select
              aria-label="Category filter"
              value={category}
              onChange={(e) => setCategory(e.target.value)}
            >
              <option value="">All categories</option>
              {categories.map((c) => (
                <option key={c} value={c}>
                  {label(c)}
                </option>
              ))}
            </select>
            <select
              aria-label="Language filter"
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
            >
              <option value="">All languages</option>
              {["en", "hi", "es", "und"].map((l) => (
                <option key={l}>{l}</option>
              ))}
            </select>
            <select
              aria-label="Rights filter"
              value={rights}
              onChange={(e) => setRights(e.target.value)}
            >
              <option value="">All rights statuses</option>
              {rightsStatuses.map((r) => (
                <option key={r} value={r}>
                  {label(r)}
                </option>
              ))}
            </select>
            {!creators && (
              <>
                <select
                  aria-label="Source filter"
                  value={source}
                  onChange={(e) => setSource(e.target.value)}
                >
                  <option value="">All sources</option>
                  {[
                    "synthetic",
                    "local",
                    "submissions",
                    "twitch",
                    "youtube",
                    "kick",
                  ].map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
                <select
                  aria-label="Candidate filter"
                  value={selection}
                  onChange={(e) => setSelection(e.target.value)}
                >
                  <option value="">All candidates</option>
                  {[
                    "queued",
                    "rights_blocked",
                    "below_threshold",
                    "daily_limit",
                    "creator_limit",
                    "category_limit",
                    "resource_budget",
                    "stale",
                    "saturated",
                  ].map((s) => (
                    <option key={s} value={s}>
                      {label(s)}
                    </option>
                  ))}
                </select>
              </>
            )}
          </div>
          <div className="table-scroll">
            <table className="discovery-table">
              <thead>
                <tr>
                  <th>{creators ? "Creator" : "Clip / creator"}</th>
                  <th>Score</th>
                  <th>Category / language</th>
                  <th>{creators ? "Audience" : "Views / velocity"}</th>
                  <th>Rights</th>
                  <th>{creators ? "Permission" : "Selection / detail"}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => {
                  if (creators) {
                    const c = row as CreatorRow;
                    return (
                      <tr key={c.streamer_id}>
                        <td>
                          <span>
                            <strong>{c.display_name}</strong>
                            <small className="source-tag">
                              {label(c.provenance)} · {c.provider_id}
                            </small>
                          </span>
                        </td>
                        <td>
                          <strong className="score-value">
                            {c.creator_score.toFixed(1)}
                          </strong>
                          <small>Creator fit</small>
                        </td>
                        <td>
                          <span>
                            {label(c.category)}
                            <small>{c.language}</small>
                          </span>
                        </td>
                        <td>
                          {metric(c.audience)}
                          <small>{metric(c.frequency)} posts/week</small>
                        </td>
                        <td>
                          <span className={"badge " + c.rights_status}>
                            {label(c.rights_status)}
                          </span>
                        </td>
                        <td>
                          <button
                            className="text-button"
                            onClick={() => setEdit(c)}
                          >
                            Manage permission
                          </button>
                        </td>
                      </tr>
                    );
                  }
                  const c = row as ClipRow;
                  return (
                    <tr key={c.clip_id}>
                      <td>
                        <span>
                          <strong>{c.title}</strong>
                          <small>{c.display_name}</small>
                          <small className="source-tag">
                            {label(c.provenance)} ·{" "}
                            {c.duration == null
                              ? "Duration unavailable"
                              : c.duration + "s"}
                            {c.duplicate_count > 0
                              ? " · Seen again " + c.duplicate_count + "×"
                              : ""}
                          </small>
                        </span>
                      </td>
                      <td>
                        <strong className="score-value">
                          {c.score.toFixed(1)}
                        </strong>
                        <small>
                          {Math.round(c.explanation.confidence * 100)}% data
                          coverage
                        </small>
                        {c.explanation.trend === "emerging" && (
                          <small>
                            Emerging ·{" "}
                            {c.explanation.velocity_basis === "observed delta"
                              ? "observed"
                              : "proxy"}
                          </small>
                        )}
                      </td>
                      <td>
                        <span>
                          {label(c.category)}
                          <small>{c.language}</small>
                        </span>
                      </td>
                      <td>
                        {metric(c.views)}
                        <small>{metric(c.velocity)} views/hour</small>
                      </td>
                      <td>
                        <span className={"badge " + c.rights_status}>
                          {label(c.rights_status)}
                        </span>
                      </td>
                      <td>
                        <span className={"badge " + c.selection_status}>
                          {label(c.selection_status)}
                        </span>
                        <button
                          className="text-button explanation-button"
                          onClick={() => setDetail(c)}
                        >
                          Explain score
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {!rows.length && (
              <div className="empty large">
                <Clapperboard size={32} />
                <h2>No matching {creators ? "creators" : "clips"}</h2>
                <p>
                  Start automation and run Discover now, or adjust your filters.
                  Local media belongs in media/inbox/.
                </p>
              </div>
            )}
          </div>
          <div className="panel-footer">
            <span>
              {total ? offset + 1 : 0}–{Math.min(offset + 25, total)} of {total}{" "}
              · Synthetic records are fictional; local rights are never assumed
            </span>
            <div className="controls">
              <button
                className="text-button"
                disabled={offset === 0}
                onClick={() => setOffset(Math.max(0, offset - 25))}
              >
                Previous
              </button>
              <button
                className="text-button"
                disabled={offset + 25 >= total}
                onClick={() => setOffset(offset + 25)}
              >
                Next
              </button>
            </div>
          </div>
        </section>
      )}
      {tab === "providers" && status && (
        <Providers
          providers={status.providers}
          runs={status.runs}
          reload={() => void reload()}
        />
      )}
      {tab === "settings" && <DiscoverySettings />}
      {tab === "outreach" && (
        <section className="panel padded">
          <h2>Creator outreach candidates</h2>
          <p>
            Drafts only. Nothing is sent automatically. Discovery and a public
            clip URL never imply commercial permission.
          </p>
          <div className="outreach-list">
            {drafts.map((d) => (
              <article key={d.id}>
                <h3>
                  {d.display_name}{" "}
                  <span className="badge">{label(d.provenance)}</span>
                </h3>
                <span className="badge">{label(d.status)}</span>
                <textarea
                  aria-label={"Outreach draft for " + d.display_name}
                  readOnly
                  rows={4}
                  value={d.draft}
                />
                <small>
                  Not sent · Review and contact the creator through an
                  authorized channel yourself.
                </small>
              </article>
            ))}
            {!drafts.length && <p>No outreach candidates yet.</p>}
          </div>
        </section>
      )}
      {edit && (
        <PermissionEditor
          creator={edit}
          close={() => setEdit(null)}
          saved={() => void reload()}
        />
      )}
      {detail && (
        <div className="modal-backdrop">
          <section
            className="modal score-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="score-title"
          >
            <div className="panel-heading">
              <h2 id="score-title">
                Why this clip scored {detail.score.toFixed(1)}
              </h2>
              <button
                className="icon-button"
                onClick={() => setDetail(null)}
                aria-label="Close score explanation"
              >
                ×
              </button>
            </div>
            <p>{detail.title}</p>
            {detail.explanation.trend === "emerging" && (
              <p>
                Emerging trend heuristic: recent growth is high relative to this
                creator's audience. The velocity basis below identifies whether
                it is observed or a proxy.
              </p>
            )}
            <p>
              Velocity: {detail.explanation.velocity_basis}. Missing metrics:{" "}
              {detail.explanation.missing.join(", ") || "none"}. Score is an
              entertainment heuristic, not a virality guarantee or permission
              verdict.
            </p>
            <div className="score-components">
              {Object.entries(detail.explanation.components).map(
                ([name, c]) => (
                  <div key={name}>
                    <span>{label(name)}</span>
                    <progress value={c.value || 0} max={1} />
                    <strong>
                      {c.missing ? "Unavailable" : c.points.toFixed(2) + " pts"}
                    </strong>
                  </div>
                ),
              )}
            </div>
            <p>
              <strong>Rights:</strong> {label(detail.rights_status)} ·{" "}
              <strong>Selection:</strong> {label(detail.selection_status)} ·
              Publishing disabled
            </p>
            <button className="secondary" onClick={() => setDetail(null)}>
              Close explanation
            </button>
          </section>
        </div>
      )}
    </div>
  );
}
