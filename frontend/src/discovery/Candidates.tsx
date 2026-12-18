import { useEffect, useState } from "react";
import { request, label } from "./api";
type Candidate = {
  id: string;
  title: string;
  score: number;
  lane: string;
  status: string;
  reason: string;
  category: string;
  reserved_bytes: number;
  processing_seconds: number;
};
export function FutureCandidates() {
  const [rows, setRows] = useState<Candidate[]>([]),
    [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    const load = () =>
      void request<Candidate[]>("discovery/candidates")
        .then((r) => {
          if (alive) {
            setRows(r);
            setError("");
          }
        })
        .catch((e) => {
          if (alive) setError(e.message);
        });
    load();
    const timer = setInterval(load, 2500);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);
  return (
    <section className="panel candidate-panel">
      <div className="panel-heading">
        <div>
          <h2>Future processing handoffs</h2>
          <p>
            Eligible local selections render with the active campaign. Synthetic
            discovery metadata has no footage. Live publishing is disabled.
          </p>
        </div>
        <span className="badge">{rows.length} latest records</span>
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Clip</th>
              <th>Lane</th>
              <th>Status</th>
              <th>Score</th>
              <th>Reserved budget</th>
              <th>Reason</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>
                  <span>
                    <strong>{r.title}</strong>
                    <small>{label(r.category)}</small>
                  </span>
                </td>
                <td>
                  <span className="badge">
                    {r.lane === "synthetic"
                      ? "Synthetic fixture"
                      : "Local / authorized source"}
                  </span>
                </td>
                <td>
                  <span className={"badge " + r.status}>{label(r.status)}</span>
                </td>
                <td>{r.score.toFixed(1)}</td>
                <td>
                  {Math.round(r.reserved_bytes / 1024 ** 2)} MB ·{" "}
                  {r.processing_seconds}s
                </td>
                <td>{r.reason}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length && (
          <p className="empty">
            No candidates selected. Discovery must meet score, rights and
            resource limits.
          </p>
        )}
      </div>
    </section>
  );
}
