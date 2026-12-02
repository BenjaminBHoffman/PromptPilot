import { useEffect, useRef, useState } from "react";
import { Authenticator } from "@aws-amplify/ui-react";
import { submitPrompt, getPrompt, listPrompts, listModels, startRun } from "./api.js";

const PREFERENCES = [
  ["balanced", "Balanced"],
  ["cheapest", "Cheapest"],
  ["best_quality", "Best quality"],
  ["fastest", "Fastest"],
];
const DONE = new Set(["RECOMMENDED", "FAILED"]);
const QUEUED_GRACE_MS = 15000;
const RUN_GRACE_MS = 30000; // stop waiting for a run the Router never created

const card = { border: "1px solid #ccc", padding: "1rem", borderRadius: 8, marginTop: "1rem" };
const badge = { background: "#fde68a", borderRadius: 4, padding: "0 6px", fontSize: "0.8em", marginLeft: 8 };
const usd = (n) => (n == null ? "-" : `$${Number(n).toFixed(6)}`);

export default function App() {
  return (
    <Authenticator signUpAttributes={["email"]}>
      {({ signOut, user }) => (
        <main style={{ maxWidth: 720, margin: "2rem auto", fontFamily: "system-ui, sans-serif" }}>
          <header style={{ display: "flex", justifyContent: "space-between" }}>
            <h1>PromptPilot</h1>
            <button onClick={signOut}>Sign out ({user?.signInDetails?.loginId})</button>
          </header>
          <Workspace />
        </main>
      )}
    </Authenticator>
  );
}

function Workspace() {
  const [text, setText] = useState("");
  const [preference, setPreference] = useState("balanced");
  const [activeId, setActiveId] = useState(null);
  const [history, setHistory] = useState([]);
  const [nextToken, setNextToken] = useState(null);
  const [models, setModels] = useState({}); // modelId -> catalog entry
  const [error, setError] = useState("");

  // No token: reload the first page. With a token: append the next page.
  async function loadHistory(token) {
    try {
      const page = await listPrompts(token);
      setHistory((old) => (token ? [...old, ...page.prompts] : page.prompts));
      setNextToken(page.nextToken || null);
    } catch (e) {
      setError(e.message);
    }
  }
  const refreshHistory = () => loadHistory(null);
  const name = (id) => models[id]?.displayName || id;

  useEffect(() => {
    refreshHistory();
    listModels()
      .then((list) => setModels(Object.fromEntries(list.map((m) => [m.modelId, m]))))
      .catch((e) => setError(e.message));
  }, []);

  async function onSubmit(e) {
    e.preventDefault();
    setError("");
    try {
      setActiveId(await submitPrompt(text, preference));
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <>
      <form onSubmit={onSubmit}>
        <textarea rows={6} style={{ width: "100%" }} value={text}
          onChange={(e) => setText(e.target.value)} placeholder="Paste your prompt" required />
        <div style={{ margin: "0.5rem 0" }}>
          {PREFERENCES.map(([value, label]) => (
            <label key={value} style={{ marginRight: "1rem" }}>
              <input type="radio" name="pref" value={value}
                checked={preference === value} onChange={() => setPreference(value)} /> {label}
            </label>
          ))}
        </div>
        <button type="submit">Recommend</button>
      </form>
      {error && <p style={{ color: "crimson" }}>{error}</p>}
      {activeId && (
        <PromptStatus key={activeId} promptId={activeId} models={models} name={name} onDone={refreshHistory} />
      )}

      <h2>History</h2>
      <ul>
        {history.map((p) => (
          <li key={p.promptId}>
            <button onClick={() => setActiveId(p.promptId)}>{p.createdAt}</button>{" "}
            {p.status} {p.category ? `(${p.category})` : ""}{" "}
            {p.recommendation ? `→ ${name(p.recommendation.modelId)}` : ""}
          </li>
        ))}
      </ul>
      {nextToken && <button onClick={() => loadHistory(nextToken)}>Load more</button>}
    </>
  );
}

function PromptStatus({ promptId, models, name, onDone }) {
  const [prompt, setPrompt] = useState(null);
  const [note, setNote] = useState("Queued");
  const [override, setOverride] = useState("");
  const [waiting, setWaiting] = useState(false); // a requested run hasn't appeared yet
  const [runError, setRunError] = useState("");
  const [pollKey, setPollKey] = useState(0); // bumped to restart polling after starting a run
  const pending = useRef(new Map()); // runId -> when we asked for it

  useEffect(() => {
    const started = Date.now();
    let stopped = false;

    async function poll() {
      try {
        const p = await getPrompt(promptId);
        if (stopped) return;
        if (!p) {
          setNote(Date.now() - started < QUEUED_GRACE_MS ? "Queued" : "Not found");
        } else {
          setPrompt(p);
          const runs = p.runs || [];
          for (const [runId, askedAt] of pending.current) {
            if (runs.some((r) => r.runId === runId) || Date.now() - askedAt > RUN_GRACE_MS) {
              pending.current.delete(runId);
            }
          }
          setWaiting(pending.current.size > 0);
          // Poll until the prompt is done and every run is DONE or FAILED.
          const busy = pending.current.size > 0 || runs.some((r) => r.status === "RUNNING");
          if (DONE.has(p.status) && !busy) { onDone(); return; }
        }
      } catch (e) {
        setNote(e.message);
      }
      if (!stopped) setTimeout(poll, 2000);
    }
    poll();
    return () => { stopped = true; };
  }, [promptId, pollKey]);

  async function run(modelId) {
    setRunError("");
    try {
      const runId = await startRun(promptId, modelId);
      pending.current.set(runId, Date.now());
      setWaiting(true);
      setPollKey((k) => k + 1);
    } catch (e) {
      setRunError(e.message);
    }
  }

  if (!prompt) return <p>{note}…</p>;
  if (prompt.status === "FAILED") return <p style={{ color: "crimson" }}>Failed: {prompt.error}</p>;
  if (prompt.status !== "RECOMMENDED") return <p>{prompt.status}…</p>;

  const rec = prompt.recommendation;
  const trace = prompt.agentTrace || [];
  const runs = [...(prompt.runs || [])].sort((a, b) => b.createdAt.localeCompare(a.createdAt));

  return (
    <>
      <section style={card}>
        <p style={{ whiteSpace: "pre-wrap" }}><strong>Prompt:</strong> {prompt.text}</p>
        <h3>
          Recommended: {name(rec.modelId)}
          {prompt.usedFallback && <span style={badge}>Fallback used</span>}
        </h3>
        <p>{rec.reason}</p>
        <p>Alternatives: {rec.alternatives.map(name).join(", ")}</p>
        <p>Estimated cost: {usd(rec.estimatedCostUsd)}</p>
      </section>

      <section style={card}>
        <h3>Agent steps</h3>
        {trace.length ? (
          <ol>
            {trace.map((s, i) => (
              <li key={i}>
                <code>{s.tool}</code>: {s.summary} <small>({s.ms} ms)</small>
              </li>
            ))}
          </ol>
        ) : (
          <p>No agent steps recorded.</p>
        )}
      </section>

      <section style={card}>
        <button onClick={() => run()}>Run on recommended</button>{" "}
        <select value={override} onChange={(e) => setOverride(e.target.value)}>
          <option value="">Choose another model</option>
          {Object.values(models).map((m) => (
            <option key={m.modelId} value={m.modelId}>{m.displayName}</option>
          ))}
        </select>{" "}
        <button onClick={() => run(override)} disabled={!override}>Run on selected</button>
        {waiting && <p>Starting run…</p>}
        {runError && <p style={{ color: "crimson" }}>{runError}</p>}
        {runs.map((r) => <RunResult key={r.runId} run={r} name={name} />)}
      </section>
    </>
  );
}

function RunResult({ run, name }) {
  return (
    <div style={{ borderTop: "1px solid #eee", marginTop: "1rem", paddingTop: "0.5rem" }}>
      <strong>{name(run.modelId) || "Run"}</strong>: {run.status}
      {run.status === "RUNNING" && "…"}
      {run.status === "FAILED" && <p style={{ color: "crimson" }}>{run.error}</p>}
      {run.status === "DONE" && (
        <>
          <p style={{ whiteSpace: "pre-wrap" }}>{run.response}</p>
          <small>
            {run.inputTokens} in / {run.outputTokens} out tokens | {run.latencyMs} ms | {usd(run.costUsd)}
          </small>
        </>
      )}
    </div>
  );
}
