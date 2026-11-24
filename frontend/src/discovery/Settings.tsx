import { useEffect, useState } from "react";
import { categories, Config, label, request } from "./api";

export function DiscoverySettings() {
  const [config, setConfig] = useState<Config | null>(null),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    void request<Config>("discovery/settings")
      .then(setConfig)
      .catch((e) => setError(e.message));
  }, []);
  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!config) return;
    setBusy(true);
    try {
      setConfig(await request<Config>("discovery/settings", config));
      setNotice("Discovery settings saved");
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (!config)
    return (
      <div className="panel padded">
        {error || "Loading discovery configuration…"}
      </div>
    );
  const numbers: [keyof Config, string, number, number, number][] = [
    ["min_score", "Minimum score", 0, 100, 1],
    ["daily_limit", "Daily candidate limit", 0, 100, 1],
    ["per_creator", "Per creator per day", 1, 10, 1],
    ["per_category", "Per category per day", 1, 100, 1],
    ["max_age_hours", "Maximum age (hours)", 1, 720, 1],
    ["max_saturation", "Maximum saturation", 0, 1, 0.05],
    ["storage_budget_mb", "Reserved storage budget (MB)", 0, 102400, 1],
    [
      "processing_budget_seconds",
      "Reserved processing budget (seconds)",
      0,
      86400,
      1,
    ],
    ["min_free_mb", "Minimum free disk space (MB)", 0, 102400, 1],
    ["page_size", "Provider page size", 10, 200, 1],
    ["max_pages", "Pages per discovery run", 1, 100, 1],
    ["max_records", "Stored clip cap", 100, 50000, 1],
  ];
  return (
    <form
      className="panel padded discovery-settings"
      onSubmit={(e) => void save(e)}
    >
      <h2>Discovery preferences and budgets</h2>
      <p>
        Conservative defaults. Limits apply across scheduled and manual runs.
        Budgets reserve future work; no processing runs in Step 2.
      </p>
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
      <fieldset>
        <legend>Preferred categories</legend>
        <div className="check-group">
          {categories.map((c) => (
            <label key={c}>
              <input
                type="checkbox"
                checked={config.categories.includes(c)}
                onChange={(e) =>
                  setConfig({
                    ...config,
                    categories: e.target.checked
                      ? [...config.categories, c]
                      : config.categories.filter((v) => v !== c),
                  })
                }
              />
              {label(c)}
            </label>
          ))}
        </div>
      </fieldset>
      <label>
        Languages (comma separated, blank means all)
        <input
          value={config.languages.join(",")}
          onChange={(e) =>
            setConfig({
              ...config,
              languages: e.target.value
                .split(",")
                .map((s) => s.trim())
                .filter(Boolean),
            })
          }
          placeholder="en,hi"
        />
      </label>
      <div className="form-grid">
        {numbers.map(([key, text, min, max, step]) => (
          <label key={key}>
            {text}
            <input
              type="number"
              required
              min={min}
              max={max}
              step={step}
              value={config[key] as number}
              onChange={(e) =>
                setConfig({ ...config, [key]: Number(e.target.value) })
              }
            />
          </label>
        ))}
      </div>
      <fieldset>
        <legend>Transparent score weights</legend>
        <p>
          Weights are normalized to 100 points. Missing measurements contribute
          zero; they are never invented.
        </p>
        <div className="form-grid weights">
          {Object.entries(config.weights).map(([key, value]) => (
            <label key={key}>
              {label(key)}
              <input
                type="number"
                required
                min={0}
                max={100}
                step={1}
                value={value}
                onChange={(e) =>
                  setConfig({
                    ...config,
                    weights: {
                      ...config.weights,
                      [key]: Number(e.target.value),
                    },
                  })
                }
              />
            </label>
          ))}
        </div>
      </fieldset>
      <button disabled={busy} type="submit">
        Save discovery settings
      </button>
    </form>
  );
}
