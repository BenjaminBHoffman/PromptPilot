"""Agent loop tests (Plan: Step 2.5). No Bedrock calls: every test replays the
real gpt-oss-120b run in fixtures/agent-normal-run.json, or an edited copy of
it. Record it with scripts/record_agent_fixture.py."""

import copy
import json
import pathlib
from decimal import Decimal

from app import agent
from app.handler import lambda_handler
from conftest import FIXTURES

KEY = {"PK": "USER#user-sub-aaaa", "SK": "PROMPT#01JD8X4K9QZ7Y6W5V4T3S2R1P0"}
CATALOG = pathlib.Path(__file__).parents[2] / "infra" / "catalog.json"
# Same prompt as fixtures/sqs-route-event.json, which the recording used.
PROMPT = {"text": "Summarize this paragraph in two sentences.", "preference": "cheapest"}
TEXT_REPLY = {
    "output": {"message": {"role": "assistant", "content": [{"text": "Nemotron is best."}]}},
    "stopReason": "end_turn",
}


def recorded():
    return json.loads((FIXTURES / "agent-normal-run.json").read_text())


def seed_catalog(table):
    for item in json.loads(CATALOG.read_text(), parse_float=Decimal):
        table.put_item(Item=item)


def tool_uses(response):
    return [c["toolUse"] for c in response["output"]["message"]["content"] if "toolUse" in c]


def submission(response):
    return next(t["input"] for t in tool_uses(response) if t["name"] == "submit_recommendation")


def with_model_id(response, model_id):
    """Copy of the recorded final response, submitting a different model_id."""
    response = copy.deepcopy(response)
    submission(response)["model_id"] = model_id
    return response


def test_normal_run_saves_agent_recommendation(table, route_event, bedrock):
    seed_catalog(table)
    responses = recorded()
    bedrock.responses = copy.deepcopy(responses)

    assert lambda_handler(route_event, None) == {"batchItemFailures": []}

    item = table.get_item(Key=KEY)["Item"]
    assert item["status"] == "RECOMMENDED"
    assert item["usedFallback"] is False
    assert item["recommendation"]["modelId"] == submission(responses[-1])["model_id"]
    assert item["agentTrace"][-1]["tool"] == "submit_recommendation"
    assert len(bedrock.calls) == len(responses)


def test_invented_model_id_gets_one_retry(table, bedrock):
    seed_catalog(table)
    responses = recorded()
    bedrock.responses = responses[:-1] + [with_model_id(responses[-1], "gpt-5-ultra"), responses[-1]]

    rec, trace, used_fallback = agent.run_agent(PROMPT, "user-sub-aaaa")

    assert used_fallback is False
    assert [s["summary"][:7] for s in trace if s["tool"] == "submit_recommendation"] == ["invalid", "submitt"]
    error = bedrock.calls[-1]["messages"][-1]["content"][0]["toolResult"]["content"][0]["text"]
    assert error.startswith("Error: model_id must be one of")


def test_invented_model_id_twice_uses_fallback(table, bedrock):
    seed_catalog(table)
    responses = recorded()
    bad = with_model_id(responses[-1], "gpt-5-ultra")
    bedrock.responses = responses[:-1] + [bad, copy.deepcopy(bad)]

    rec, trace, used_fallback = agent.run_agent(PROMPT, "user-sub-aaaa")

    assert used_fallback is True
    assert rec["modelId"] == "nemotron-nano-9b-v2"  # the rule for a short "cheapest" prompt


def test_plain_text_reply_is_nudged_then_finishes(table, bedrock):
    seed_catalog(table)
    bedrock.responses = [TEXT_REPLY] + recorded()

    rec, trace, used_fallback = agent.run_agent(PROMPT, "user-sub-aaaa")

    assert used_fallback is False
    assert trace[0]["tool"] == "text"
    nudge = bedrock.calls[1]["messages"][-1]["content"][0]["text"]
    assert nudge == "Call submit_recommendation to finish."


def test_never_calling_submit_hits_step_cap(table, bedrock):
    seed_catalog(table)
    data_tool_call = next(
        r for r in recorded()
        if tool_uses(r) and all(t["name"] != "submit_recommendation" for t in tool_uses(r))
    )
    bedrock.responses = [copy.deepcopy(data_tool_call) for _ in range(agent.MAX_STEPS + 2)]

    rec, trace, used_fallback = agent.run_agent(PROMPT, "user-sub-aaaa")

    assert used_fallback is True
    assert len(bedrock.calls) == agent.MAX_STEPS
