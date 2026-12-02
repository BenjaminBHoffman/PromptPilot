import copy
import json
import os
import pathlib

import boto3
import pytest
from moto import mock_aws

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def aws_env(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("TABLE_NAME", "promptpilot-test")
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.delenv("FAULT_INJECT", raising=False)


class FakeBedrock:
    """Stands in for bedrock-runtime. Replays `responses` in order, then
    replies in plain text, which sends the agent to the rule-based fallback."""

    def __init__(self):
        self.responses = []
        self.calls = []

    def converse(self, **kwargs):
        self.calls.append(copy.deepcopy(kwargs))  # what was sent at this step
        if self.responses:
            return self.responses.pop(0)
        return {
            "output": {
                "message": {"role": "assistant", "content": [{"text": "No tool call."}]}
            },
            "stopReason": "end_turn",
        }


@pytest.fixture(autouse=True)
def bedrock(monkeypatch):
    """No test calls real Bedrock. Step 2.5 adds recorded responses."""
    from app import agent

    fake = FakeBedrock()
    monkeypatch.setattr(agent, "_bedrock", fake)
    return fake


@pytest.fixture
def table():
    with mock_aws():
        from app import handler, tools

        handler._table = None
        tools._table = None
        tools._catalog = None
        ddb = boto3.resource("dynamodb", region_name="us-east-1")
        t = ddb.create_table(
            TableName="promptpilot-test",
            KeySchema=[
                {"AttributeName": "PK", "KeyType": "HASH"},
                {"AttributeName": "SK", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "PK", "AttributeType": "S"},
                {"AttributeName": "SK", "AttributeType": "S"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        yield t
        handler._table = None
        tools._table = None
        tools._catalog = None


@pytest.fixture
def route_event():
    """Fresh copy of the sample SQS event each time."""
    return json.loads((FIXTURES / "sqs-route-event.json").read_text())


def set_body(event, **changes):
    body = json.loads(event["Records"][0]["body"])
    body.update(changes)
    event["Records"][0]["body"] = json.dumps(body)
    return event
