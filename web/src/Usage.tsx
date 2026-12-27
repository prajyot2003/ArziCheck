import { useEffect, useState } from "react";
import { api, label, when, type ApiError, type Usage as UsageData } from "./api";

const seconds = (ms: number | null) => (ms === null ? "None yet" : `${(ms / 1000).toFixed(1)} s`);
const spread = (ms: UsageData["callMs"]) => (ms.p50 === null ? "None yet" : `${seconds(ms.p50)} typical (p50), ${seconds(ms.p95)} slow (p95)`);
const dollars = (usd: number | null) => (usd === null ? "Not known" : `$${usd.toFixed(5)}`);

/** For admins: how fast the model answers, what it costs and what went wrong. */
export default function Usage() {
  const [usage, setUsage] = useState<UsageData | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    api<UsageData>("GET", "/usage").then(setUsage, setError);
  }, []);

  if (error) return <p className="error" role="alert">{error.message}</p>;
  if (!usage) return <p>Loading...</p>;
  const errors = Object.entries(usage.errors).map(([code, n]) => `${n} ${code}`).join(", ");
  return (
    <div className="usage">
      <h1>Model usage</h1>
      <p className="lead">The latest {usage.calls} calls to the model. No document text or names are logged. Costs use the provider's list price.</p>
      <dl>
        <div><dt>Checks that used the model</dt><dd>{usage.checks}</dd></div>
        <div><dt>Questions to the assistant</dt><dd>{usage.questions}</dd></div>
        <div><dt>Tools it asked for</dt><dd>{usage.tools.map((t) => `${label(t.tool)} ${t.count}${t.outcome === "ok" ? "" : ` (${t.outcome.replace("_", " ")})`}`).join(", ") || "None yet"}</dd></div>
        <div><dt>Reading time per check</dt><dd>{spread(usage.checkMs)}</dd></div>
        <div><dt>Time per call</dt><dd>{spread(usage.callMs)}</dd></div>
        <div><dt>Cost per check</dt><dd>{dollars(usage.costPerCheckUsd)} (median)</dd></div>
        <div><dt>Total cost</dt><dd>{dollars(usage.totalCostUsd)}</dd></div>
        <div><dt>Errors</dt><dd>{errors || "None"}</dd></div>
      </dl>
      <h2>Latest calls</h2>
      <div className="scroll">
        <table>
          <thead><tr><th>Time</th><th>For</th><th>Model</th><th>Took</th><th>Tokens in / out</th><th>Cost</th><th>Error</th></tr></thead>
          <tbody>
            {usage.recent.map((c, n) => (
              <tr key={n}>
                <td>{when(c.at)}</td><td>{c.purpose === "assistant" ? "Question" : "Reading"}</td><td>{c.model}</td><td>{seconds(c.ms)}</td>
                <td>{c.input_tokens ?? "?"} / {c.output_tokens ?? "?"}</td><td>{dollars(c.cost_usd)}</td><td>{c.error ?? ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
