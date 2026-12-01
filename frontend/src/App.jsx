import { useEffect, useState } from "react";
import { Authenticator } from "@aws-amplify/ui-react";
import { submitPrompt, getPrompt, listPrompts } from "./api.js";

const PREFERENCES = [
  ["balanced", "Balanced"],
  ["cheapest", "Cheapest"],
  ["best_quality", "Best quality"],
  ["fastest", "Fastest"],
];
const DONE = new Set(["RECOMMENDED", "FAILED"]);
const QUEUED_GRACE_MS = 15000;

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
  const [error, setError] = useState("");

  const refreshHistory = () => listPrompts().then(setHistory).catch((e) => setError(e.message));
  useEffect(() => { refreshHistory(); }, []);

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
      {activeId && <PromptStatus promptId={activeId} onDone={refreshHistory} />}

      <h2>History</h2>
      <ul>
        {history.map((p) => (
          <li key={p.promptId}>
            <button onClick={() => setActiveId(p.promptId)}>{p.createdAt}</button>{" "}
            {p.status} {p.recommendation ? `→ ${p.recommendation.modelId}` : ""}
          </li>
        ))}
      </ul>
    </>
  );
}

function PromptStatus({ promptId, onDone }) {
  const [prompt, setPrompt] = useState(null);
  const [note, setNote] = useState("Queued");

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
          if (DONE.has(p.status)) { onDone(); return; }
        }
      } catch (e) {
        setNote(e.message);
      }
      if (!stopped) setTimeout(poll, 2000);
    }
    poll();
    return () => { stopped = true; };
  }, [promptId]);

  if (!prompt) return <p>{note}…</p>;
  if (prompt.status === "FAILED") return <p style={{ color: "crimson" }}>Failed: {prompt.error}</p>;
  if (prompt.status !== "RECOMMENDED") return <p>{prompt.status}…</p>;

  const rec = prompt.recommendation;
  return (
    <section style={{ border: "1px solid #ccc", padding: "1rem", borderRadius: 8 }}>
      <h3>Recommended: {rec.modelId}</h3>
      <p>{rec.reason}</p>
      <p>Alternatives: {rec.alternatives.join(", ")}</p>
      {prompt.usedFallback && <p><em>Rule-based fallback</em></p>}
    </section>
  );
}
