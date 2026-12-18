import { useEffect, useState } from "react";
import { request, label } from "../discovery/api";
type Video = {
  id: string;
  playable: boolean;
  video_url: string;
  encoder: string;
  processing_seconds: number;
  metadata: {
    title: string;
    description: string;
    commentary: string;
    hook: string;
    hashtags: string[];
  };
  qc: { passed: boolean; errors: string[] };
};
type Campaign = {
  id: string;
  name: string;
  active: number;
  template: Record<string, unknown>;
};
type Status = {
  jobs: {
    job_id: string;
    stage: string;
    status: string;
    attempts: number;
    report_json: string;
  }[];
  models: Record<string, boolean>;
};
const defaultTemplate = {
  name: "My clipping campaign",
  brief: "Explain the specific turning point without inventing context.",
  layout: "auto",
  min_duration: 20,
  max_duration: 35,
  commentary: true,
  narration: false,
  captions: true,
  require_speech: true,
  language: "en",
  watermark: "",
  logo: null,
  logo_evidence: "",
  music: null,
  music_evidence: "",
  music_volume: 0.12,
  hashtags: [],
  attribution: "",
  disclosure: "",
  font_size: 64,
  max_source_minutes: 30,
};
export function GenerationStudio() {
  const [videos, setVideos] = useState<Video[]>([]),
    [campaigns, setCampaigns] = useState<Campaign[]>([]),
    [status, setStatus] = useState<Status | null>(null),
    [template, setTemplate] = useState(
      JSON.stringify(defaultTemplate, null, 2),
    ),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);
  async function load() {
    try {
      const [v, c, s] = await Promise.all([
        request<Video[]>("generation/videos"),
        request<Campaign[]>("generation/campaigns"),
        request<Status>("generation/status"),
      ]);
      setVideos(v);
      setCampaigns(c);
      setStatus(s);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), 3000);
    return () => clearInterval(timer);
  }, []);
  async function action(path: string, body: unknown = {}) {
    setBusy(true);
    try {
      await request(path, body);
      setError("");
      setNotice(
        "Saved. Eligible local candidates process while automation is running.",
      );
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}
      <section className="panel padded">
        <div className="panel-heading">
          <div>
            <h2>Campaign video generation</h2>
            <p>
              Local footage only · rights checked at render and download · live
              publishing disabled
            </p>
          </div>
          <button
            disabled={busy}
            onClick={() => void action("generation/schedule")}
          >
            Process eligible candidates
          </button>
        </div>
        <p>
          {Object.entries(status?.models || {})
            .map(
              ([name, ready]) =>
                `${label(name)}: ${ready ? "ready" : "missing"}`,
            )
            .join(" · ")}
        </p>
        <details>
          <summary>Campaign templates and editing requirements</summary>
          <p>
            Save and activate a template to enable automatic rendering. Asset
            paths are relative to media/ and require permission evidence. Set
            commentary:false and narration:false for campaigns that prohibit
            commentary. Auto layout detects stable edge faces; otherwise it uses
            a blurred fit. Use facecam:[x,y,width,height] for a precise
            normalized rectangle.
          </p>
          <label>
            Load saved campaign
            <select
              aria-label="Load campaign"
              defaultValue=""
              onChange={(e) => {
                const c = campaigns.find((c) => c.id === e.target.value);
                if (c) setTemplate(JSON.stringify(c.template, null, 2));
              }}
            >
              <option value="">New template</option>
              {campaigns.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                  {c.active ? " · active" : ""}
                </option>
              ))}
            </select>
          </label>
          <textarea
            aria-label="Campaign JSON"
            value={template}
            onChange={(e) => setTemplate(e.target.value)}
            rows={17}
            style={{ width: "100%" }}
          />
          <button
            disabled={busy}
            onClick={() => {
              try {
                void action("generation/campaigns", {
                  template: JSON.parse(template),
                  active: true,
                });
              } catch (e) {
                setError("Campaign JSON is invalid");
              }
            }}
          >
            Save and activate campaign
          </button>
        </details>
        <div className="activity-list">
          {status?.jobs.slice(0, 10).map((j) => (
            <div className="log-row" key={j.job_id}>
              <span className={"badge " + j.status}>{label(j.status)}</span>
              <strong>{j.stage}</strong>
              <span>Attempt {j.attempts}</span>
              {["failed", "cancelled"].includes(j.status) && (
                <button
                  className="text-button"
                  disabled={busy}
                  onClick={() => void action("generation/retry/" + j.job_id)}
                >
                  Retry with current campaign
                </button>
              )}
              {j.stage === "rejected" && (
                <small>{JSON.parse(j.report_json).error}</small>
              )}
            </div>
          ))}
        </div>
      </section>
      <div className="generated-grid">
        {videos.map((v) => (
          <article className="panel padded" key={v.id}>
            <h2>{v.metadata.title}</h2>
            <p>
              {v.encoder} · {v.processing_seconds}s · QC{" "}
              {v.qc.passed ? "passed" : "rejected"}
            </p>
            {v.playable ? (
              <video
                controls
                preload="metadata"
                src={v.video_url}
                style={{ width: "100%", maxHeight: 580, background: "#050708" }}
              />
            ) : (
              <p className="error">
                Current source rights block access to this output.
              </p>
            )}
            <p>{v.metadata.commentary || "Commentary disabled by campaign."}</p>
            <div className="controls">
              <a
                className="badge"
                href={v.video_url}
                download="clipflow-video.mp4"
              >
                Download MP4
              </a>
              <a
                className="badge"
                href={"/api/generation/videos/" + v.id + "/metadata"}
              >
                Download metadata
              </a>
              <a
                className="badge"
                href={"/api/generation/videos/" + v.id + "/subtitles"}
              >
                Subtitles
              </a>
            </div>
            <details>
              <summary>
                Copyable upload metadata · editorial review required
              </summary>
              <textarea
                readOnly
                rows={7}
                aria-label={"Upload metadata for " + v.id}
                value={v.metadata.title + "\n\n" + v.metadata.description}
                style={{ width: "100%" }}
              />
              <button
                className="secondary"
                onClick={() =>
                  void navigator.clipboard
                    .writeText(
                      v.metadata.title + "\n\n" + v.metadata.description,
                    )
                    .then(() => setNotice("Metadata copied"))
                    .catch(() =>
                      setError("Select and copy the metadata text manually."),
                    )
                }
              >
                Copy upload metadata
              </button>
            </details>
          </article>
        ))}
      </div>
      {!videos.length && (
        <section className="panel padded">
          <h2>No generated videos yet</h2>
          <p>
            Activate a campaign, document source permissions in Streamers, and
            start automation. Synthetic discovery metadata has no video file and
            is not rendered. Local candidates must meet the discovery thresholds
            and campaign rules.
          </p>
        </section>
      )}
    </div>
  );
}
