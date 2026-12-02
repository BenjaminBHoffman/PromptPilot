import { fetchAuthSession } from "aws-amplify/auth";
import { ulid } from "ulid";

const API_URL = import.meta.env.VITE_API_URL?.replace(/\/$/, "");

async function authHeaders() {
  const session = await fetchAuthSession();
  return {
    Authorization: `Bearer ${session.tokens.accessToken.toString()}`,
    "Content-Type": "application/json",
  };
}

// POST goes straight to SQS, so the response body is SQS's, not ours.
// We generate the promptId (a ULID) here and use it to poll.
export async function submitPrompt(text, preference) {
  const promptId = ulid();
  const res = await fetch(`${API_URL}/prompts`, {
    method: "POST",
    headers: await authHeaders(),
    body: JSON.stringify({ promptId, text, preference, autoRun: false }),
  });
  if (!res.ok) throw new Error(`Submit failed: ${res.status}`);
  return promptId;
}

// Returns null on 404 (the Router may not have written the item yet).
export async function getPrompt(promptId) {
  const res = await fetch(`${API_URL}/prompts/${promptId}`, { headers: await authHeaders() });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`Load failed: ${res.status}`);
  return res.json();
}

// One page of history, newest first: { prompts, nextToken }. Pass nextToken for the next page.
export async function listPrompts(nextToken) {
  const query = nextToken ? `?nextToken=${encodeURIComponent(nextToken)}` : "";
  const res = await fetch(`${API_URL}/prompts${query}`, { headers: await authHeaders() });
  if (!res.ok) throw new Error(`History failed: ${res.status}`);
  return res.json();
}

export async function listModels() {
  const res = await fetch(`${API_URL}/models`, { headers: await authHeaders() });
  if (!res.ok) throw new Error(`Models failed: ${res.status}`);
  return (await res.json()).models;
}

// Like submitPrompt: the reply is SQS's, so we make the runId here.
// Without a modelId the Router runs the recommended model.
export async function startRun(promptId, modelId) {
  const runId = ulid();
  const res = await fetch(`${API_URL}/prompts/${promptId}/runs`, {
    method: "POST",
    headers: await authHeaders(),
    body: JSON.stringify(modelId ? { runId, modelId } : { runId }),
  });
  if (!res.ok) throw new Error(`Run failed: ${res.status}`);
  return runId;
}
