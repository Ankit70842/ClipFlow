import { useState } from "react";
import { X, ShieldCheck } from "lucide-react";
import { CreatorRow, label, request, rightsStatuses } from "./api";

export function PermissionEditor({
  creator,
  close,
  saved,
}: {
  creator: CreatorRow;
  close: () => void;
  saved: () => void;
}) {
  const [status, setStatus] = useState(creator.rights_status),
    [evidence, setEvidence] = useState(creator.evidence || ""),
    [restrictions, setRestrictions] = useState(creator.restrictions || ""),
    [attribution, setAttribution] = useState(creator.attribution || ""),
    [expires, setExpires] = useState(
      creator.expires_at
        ? new Date(creator.expires_at).toISOString().slice(0, 16)
        : "",
    );
  const [platforms, setPlatforms] = useState<string[]>(
      JSON.parse(creator.platforms_json || "[]"),
    ),
    [commercial, setCommercial] = useState(false),
    [commentary, setCommentary] = useState(false),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await request("discovery/permissions/" + creator.streamer_id, {
        status,
        evidence,
        platforms,
        commercial_reuse: commercial,
        commentary_allowed: commentary,
        restrictions,
        attribution,
        expires_at: expires ? new Date(expires + "Z").toISOString() : null,
      });
      saved();
      close();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="modal-backdrop">
      <form
        className="modal permission-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="permission-title"
        onSubmit={(e) => void save(e)}
      >
        <div className="panel-heading">
          <h2 id="permission-title">Content permission</h2>
          <button
            type="button"
            className="icon-button"
            onClick={close}
            aria-label="Close permissions"
          >
            <X size={18} />
          </button>
        </div>
        <p>
          <strong>{creator.display_name}</strong> · {label(creator.provenance)}
        </p>
        {creator.provenance === "synthetic" && (
          <p className="demo-banner">
            Fictional fixture only. This form never represents real creator
            consent.
          </p>
        )}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <label>
          Rights status
          <select
            aria-label="Rights status"
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          >
            {rightsStatuses.map((s) => (
              <option key={s} value={s}>
                {label(s)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Permission evidence
          <textarea
            value={evidence}
            maxLength={4000}
            rows={3}
            onChange={(e) => setEvidence(e.target.value)}
            placeholder="Document reference and explicit commercial reuse authorization"
          />
        </label>
        <div className="check-group">
          {["youtube", "instagram"].map((p) => (
            <label key={p}>
              <input
                type="checkbox"
                checked={platforms.includes(p)}
                onChange={(e) =>
                  setPlatforms(
                    e.target.checked
                      ? [...platforms, p]
                      : platforms.filter((v) => v !== p),
                  )
                }
              />
              {label(p)}
            </label>
          ))}
        </div>
        <label>
          Restrictions
          <textarea
            rows={2}
            value={restrictions}
            maxLength={2000}
            onChange={(e) => setRestrictions(e.target.value)}
            placeholder="Any restrictions block automatic selection pending review"
          />
        </label>
        <label>
          Attribution requirements
          <input
            value={attribution}
            maxLength={1000}
            onChange={(e) => setAttribution(e.target.value)}
          />
        </label>
        <label>
          Expiration (UTC, optional)
          <input
            type="datetime-local"
            value={expires}
            onChange={(e) => setExpires(e.target.value)}
          />
        </label>
        {status === "authorized" && (
          <div className="check-group vertical">
            <label>
              <input
                type="checkbox"
                required
                checked={commercial}
                onChange={(e) => setCommercial(e.target.checked)}
              />{" "}
              Evidence explicitly permits commercial reuse
            </label>
            <label>
              <input
                type="checkbox"
                required
                checked={commentary}
                onChange={(e) => setCommentary(e.target.checked)}
              />{" "}
              Evidence explicitly permits original commentary adaptations
            </label>
          </div>
        )}
        <p>
          Revocation blocks queued handoffs immediately. Publishing remains
          disabled.
        </p>
        <div className="controls">
          <button type="button" className="secondary" onClick={close}>
            Cancel
          </button>
          <button type="submit" disabled={busy}>
            <ShieldCheck size={16} /> Save permission
          </button>
        </div>
      </form>
    </div>
  );
}
