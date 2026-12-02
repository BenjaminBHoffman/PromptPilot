"""Record one real agent run for the unit tests (Plan: Step 2.5).

Runs the sample prompt from router/tests/fixtures/sqs-route-event.json through
the agent on real Bedrock and saves each Converse response to
router/tests/fixtures/agent-normal-run.json. The tests replay it, so CI never
spends tokens. Rerun only if the agent model, the tools, or the catalog change.

From the router folder, with the venv active:
    export AWS_PROFILE=promptpilot
    export TABLE_NAME=promptpilot
    python3 ../scripts/record_agent_fixture.py
"""

import json
import pathlib
import sys

import boto3

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "router"))
from app import agent, tools  # noqa: E402

MODEL_ID = "openai.gpt-oss-120b-1:0"  # the Step 2.4 pick
FIXTURES = ROOT / "router" / "tests" / "fixtures"
OUT = FIXTURES / "agent-normal-run.json"


class RecordingBedrock:
    """Wraps the real client and keeps every Converse response."""

    def __init__(self, client):
        self.client = client
        self.responses = []

    def converse(self, **kwargs):
        resp = self.client.converse(**kwargs)
        resp.pop("ResponseMetadata", None)  # request IDs and HTTP headers
        self.responses.append(resp)
        return resp


def main():
    event = json.loads((FIXTURES / "sqs-route-event.json").read_text())
    body = json.loads(event["Records"][0]["body"])
    prompt_item = {"text": body["text"], "preference": body["preference"]}

    recorder = RecordingBedrock(boto3.client("bedrock-runtime", region_name="us-east-1"))
    agent._bedrock = recorder
    agent.ROUTER_MODEL_ID = MODEL_ID
    rec, trace, used_fallback = agent.run_agent(prompt_item, "fixture-recording")

    for step in trace:
        print(step)
    # The tests need a clean run: data tools, then one valid submission.
    used_data_tool = any(s["tool"] in tools.TOOLS for s in trace)
    clean = all(s["tool"] in tools.TOOLS or s["summary"] == "submitted" for s in trace)
    if used_fallback or not used_data_tool or not clean:
        sys.exit("Not a clean run (fallback, text reply, or invalid submit). Run it again.")

    OUT.write_text(json.dumps(recorder.responses, indent=2, default=str) + "\n")
    print(f"Recommended {rec['modelId']}. Saved {len(recorder.responses)} responses to {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
