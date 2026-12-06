import pathlib
import sys

import boto3
import pytest
from moto import mock_aws

# Run from read_api/: `python -m pytest`. The handler is a top-level module there.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import handler  # noqa: E402


@pytest.fixture(autouse=True)
def aws_env(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("TABLE_NAME", "promptpilot-test")
    monkeypatch.delenv("AWS_PROFILE", raising=False)


@pytest.fixture
def table():
    with mock_aws():
        handler._table = None
        t = boto3.resource("dynamodb", region_name="us-east-1").create_table(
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
