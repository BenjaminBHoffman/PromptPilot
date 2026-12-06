"""Shared helpers for the Phase 3-5 tests (not a test module)."""

import copy
import json
import pathlib
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from botocore.exceptions import ClientError

from conftest import FIXTURES

CATALOG = pathlib.Path(__file__).parents[2] / "infra" / "catalog.json"
USER = "user-sub-aaaa"
PROMPT_ID = "01JD8X4K9QZ7Y6W5V4T3S2R1P0"  # the prompt in fixtures/sqs-route-event.json
RUN_ID = "01JD8X4K9QZ7Y6W5V4T3S2R1R0"  # the run in fixtures/sqs-run-event.json
PROMPT_KEY = {"PK": f"USER#{USER}", "SK": f"PROMPT#{PROMPT_ID}"}
RUN_KEY = {"PK": f"PROMPT#{PROMPT_ID}", "SK": f"RUN#{RUN_ID}"}
AUTO_RUN_KEY = {"PK": f"PROMPT#{PROMPT_ID}", "SK": f"RUN#{PROMPT_ID}"}  # autoRun reuses the prompt's ULID
QUEUE_ARN = "arn:aws:sqs:us-east-1:123456789012:promptpilot-jobs"
QUEUE_URL = "https://sqs.us-east-1.amazonaws.com/123456789012/promptpilot-jobs"
RECOMMENDATION = {
    "modelId": "nemotron-nano-9b-v2",
    "reason": "Cheapest model that can summarize.",
    "alternatives": ["gpt-oss-120b", "qwen3-next-80b"],
    "category": "summarize",
}
# A model's reply to a RUN: reasoning, then the answer.
ANSWER = {
    "output": {"message": {"role": "assistant", "content": [{"text": "<think>Plan it.</think>\nTwo sentences."}]}},
    "stopReason": "end_turn",
    "usage": {"inputTokens": 100, "outputTokens": 50, "totalTokens": 150},
}


def aws_error(code, http_status):
    return ClientError(
        {"Error": {"Code": code, "Message": "test"}, "ResponseMetadata": {"HTTPStatusCode": http_status}},
        "Converse",
    )


def recorded():
    """The real gpt-oss-120b agent run (see test_agent.py)."""
    return json.loads((FIXTURES / "agent-normal-run.json").read_text())


def seed_catalog(table):
    for item in json.loads(CATALOG.read_text(), parse_float=Decimal):
        table.put_item(Item=item)


def iso(minutes_ago=0):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")


def put_prompt(table, status="RECOMMENDED", minutes_ago=0, **fields):
    item = {
        **PROMPT_KEY,
        "text": "Summarize this paragraph in two sentences.",
        "preference": "cheapest",
        "autoRun": False,
        "status": status,
        "agentTrace": [],
        "createdAt": iso(minutes_ago),
        "updatedAt": iso(minutes_ago),
    }
    if status == "RECOMMENDED":
        item["recommendation"] = RECOMMENDATION
    table.put_item(Item={**item, **fields})


def put_run(table, key=RUN_KEY, status="RUNNING", minutes_ago=0, owner=USER):
    table.put_item(Item={
        **key,
        "ownerSub": owner,
        "modelId": "nemotron-nano-9b-v2",
        "status": status,
        "createdAt": iso(minutes_ago),
        "updatedAt": iso(minutes_ago),
    })


def get(table, key):
    return table.get_item(Key=key).get("Item")


def run_event(user=USER, **body_changes):
    """fixtures/sqs-run-event.json, sent by `user`, with body changes."""
    event = json.loads((FIXTURES / "sqs-run-event.json").read_text())
    record = event["Records"][0]
    record["body"] = json.dumps({**json.loads(record["body"]), **body_changes})
    record["messageAttributes"]["userSub"]["stringValue"] = user
    return event


def delivery(event, n, from_queue=False):
    """The same SQS message on its nth receive. from_queue adds the
    eventSourceARN a real SQS event has (the Router needs it to retry soon)."""
    record = event["Records"][0]
    record["attributes"]["ApproximateReceiveCount"] = str(n)
    if from_queue:
        record["eventSourceARN"] = QUEUE_ARN
    return event


def scripted(fake, *steps):
    """Make the fake Bedrock return or raise each step in order (and still
    record every call)."""
    steps = list(steps)

    def converse(**kwargs):
        fake.calls.append(copy.deepcopy(kwargs))
        step = steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return copy.deepcopy(step)

    fake.converse = converse


def emf(capsys):
    """The EMF metric lines printed so far."""
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    return [line for line in lines if "_aws" in line]


def logged(caplog, event):
    """The JSON log lines with this event name."""
    out = []
    for record in caplog.records:
        try:
            fields = json.loads(record.getMessage())
        except ValueError:
            continue
        if isinstance(fields, dict) and fields.get("event") == event:
            out.append(fields)
    return out
