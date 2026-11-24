import { useState } from "react";
import { Provider, label, request, Run } from "./api";

export function Providers({
  providers,
  runs,
  reload,
}: {
  providers: Provider[];
  runs: Run[];
  reload: () => void;
}) {
  const [error, setError] = useState(""),
    [busy, setBusy] = useState("");
  async function save(provider: Provider, form: HTMLFormElement) {
    setBusy(provider.id);
    setError("");
    const data = new FormData(form);
    try {
      await request("discovery/providers/" + provider.id, {
        enabled: data.get("enabled") === "on",
        interval_seconds: Number(data.get("interval")) * 60,
        ...(["local", "submissions"].includes(provider.id)
          ? { local_folder: String(data.get("folder")) }
          : {}),
      });
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  }
  return (
    <>
      <section className="panel padded">
        <h2>Provider health and schedule</h2>
        <p>
          One provider at a time. Polling defaults to 30 minutes. Pausing
          automation suspends scheduling. External adapters cannot be enabled in
          this milestone.
        </p>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="provider-grid">
          {providers.map((p) => (
            <form
              key={p.id}
              className="provider-card"
              onSubmit={(e) => {
                e.preventDefault();
                void save(p, e.currentTarget);
              }}
            >
              <div className="inline">
                <h3>{label(p.id)}</h3>
                <span
                  className={
                    "badge " +
                    (p.health === "healthy"
                      ? "completed"
                      : p.health === "error"
                        ? "failed"
                        : "")
                  }
                >
                  {p.health}
                </span>
              </div>
              <span className="source-tag">{p.mode}</span>
              <p>
                {p.last_success
                  ? "Last success " +
                    new Date(p.last_success * 1000).toLocaleString()
                  : "No completed discovery yet"}
              </p>
              <p>
                {p.enabled
                  ? "Next eligible " +
                    new Date(
                      Math.max(p.next_run, p.backoff_until) * 1000,
                    ).toLocaleString()
                  : "Not scheduled"}
              </p>
              {p.last_error && (
                <p className="muted">Last result: {p.last_error}</p>
              )}
              <label className="check-label">
                <input
                  name="enabled"
                  type="checkbox"
                  defaultChecked={!!p.enabled}
                  disabled={p.mode === "offline adapter"}
                />{" "}
                Enable provider
              </label>
              <label>
                Polling interval (minutes)
                <input
                  name="interval"
                  type="number"
                  required
                  min={5}
                  max={1440}
                  defaultValue={p.interval_seconds / 60}
                />
              </label>
              {["local", "submissions"].includes(p.id) && (
                <label>
                  Inbox inside media/
                  <input
                    name="folder"
                    defaultValue={
                      JSON.parse(p.config_json).folder ||
                      (p.id === "local" ? "inbox" : "submissions")
                    }
                    required
                  />
                </label>
              )}
              <button
                className="secondary"
                disabled={busy === p.id || p.mode === "offline adapter"}
              >
                Save {label(p.id)}
              </button>
            </form>
          ))}
        </div>
      </section>
      <section className="panel">
        <div className="panel-heading">
          <h2>Discovery history</h2>
          <span className="muted">Latest 20 runs</span>
        </div>
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Provider / time</th>
                <th>Status</th>
                <th>Pages</th>
                <th>New clips</th>
                <th>Duplicates</th>
                <th>Selected</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => (
                <tr key={r.id}>
                  <td>
                    <span>
                      <strong>{label(r.provider_id)}</strong>
                      <small>
                        {new Date(r.started_at * 1000).toLocaleString()}
                      </small>
                    </span>
                  </td>
                  <td>
                    <span className={"badge " + r.status}>
                      {label(r.status)}
                    </span>
                    {r.error_code && <small>{r.error_code}</small>}
                  </td>
                  <td>{r.pages}</td>
                  <td>{r.discovered}</td>
                  <td>{r.duplicates}</td>
                  <td>{r.selected}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!runs.length && <p className="empty">No discovery runs yet.</p>}
        </div>
      </section>
    </>
  );
}
