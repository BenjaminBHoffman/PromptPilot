"""Read Lambda tests (Plan: Steps 1.5 and 5.1). DynamoDB is mocked with moto.
The security checklist's "another user's prompt returns 404" lives here."""

import base64
import json
from decimal import Decimal

import pytest

import handler

A, B = "user-a", "user-b"
PROMPT_ID = "01JD8X4K9QZ7Y6W5V4T3S2R1P0"


def call(route, sub=A, path=None, query=None):
    event = {"routeKey": route, "pathParameters": path, "queryStringParameters": query}
    if sub:
        event["requestContext"] = {"authorizer": {"jwt": {"claims": {"sub": sub}}}}
    result = handler.lambda_handler(event, None)
    return result["statusCode"], json.loads(result["body"])


def ulid(n):
    """A valid ULID; a higher n sorts later (newer)."""
    return f"01JD8X4K9QZ7Y6W5V4T3S2{n:04d}"


def token(key):
    return base64.urlsafe_b64encode(json.dumps(key).encode()).decode()


def put_prompt(table, sub, prompt_id):
    table.put_item(Item={
        "PK": f"USER#{sub}",
        "SK": f"PROMPT#{prompt_id}",
        "text": "hello",
        "preference": "cheapest",
        "status": "RECOMMENDED",
        "createdAt": "2026-12-01T00:00:00+00:00",
    })


def put_run(table, prompt_id, run_id, owner):
    table.put_item(Item={
        "PK": f"PROMPT#{prompt_id}",
        "SK": f"RUN#{run_id}",
        "ownerSub": owner,
        "status": "DONE",
        "inputTokens": 100,
        "costUsd": Decimal("0.0000175"),
    })


def test_health_needs_no_token():
    status, body = call("GET /health", sub=None)
    assert (status, body) == (200, {"status": "ok"})


def test_missing_sub_is_401(table):
    status, _ = call("GET /prompts", sub=None)
    assert status == 401


def test_own_prompt_comes_back_with_its_runs(table):
    put_prompt(table, A, PROMPT_ID)
    put_run(table, PROMPT_ID, ulid(1), A)

    status, body = call("GET /prompts/{id}", path={"id": PROMPT_ID})

    assert status == 200
    assert body["promptId"] == PROMPT_ID
    assert "PK" not in body and "SK" not in body
    [run] = body["runs"]
    assert run["runId"] == ulid(1)
    assert "ownerSub" not in run
    assert (run["inputTokens"], run["costUsd"]) == (100, 0.0000175)


def test_another_users_prompt_is_404(table):
    put_prompt(table, A, PROMPT_ID)

    status, body = call("GET /prompts/{id}", sub=B, path={"id": PROMPT_ID})

    assert (status, body) == (404, {"error": "not found"})


def test_runs_owned_by_someone_else_are_hidden(table):
    put_prompt(table, A, PROMPT_ID)
    put_run(table, PROMPT_ID, ulid(1), A)
    put_run(table, PROMPT_ID, ulid(2), B)

    _, body = call("GET /prompts/{id}", path={"id": PROMPT_ID})

    assert [r["runId"] for r in body["runs"]] == [ulid(1)]


def test_bad_prompt_id_is_404(table):
    status, _ = call("GET /prompts/{id}", path={"id": "CATALOG"})
    assert status == 404


def test_history_is_newest_first_paged_and_only_mine(table):
    for n in range(25):
        put_prompt(table, A, ulid(n))
    put_prompt(table, B, ulid(99))

    status, first = call("GET /prompts")
    assert status == 200
    assert [p["promptId"] for p in first["prompts"]] == [ulid(n) for n in range(24, 4, -1)]
    assert "text" not in first["prompts"][0]  # history leaves out the prompt text

    _, second = call("GET /prompts", query={"nextToken": first["nextToken"]})
    assert [p["promptId"] for p in second["prompts"]] == [ulid(n) for n in range(4, -1, -1)]
    assert "nextToken" not in second


def test_another_users_next_token_is_rejected(table):
    put_prompt(table, B, ulid(1))

    status, _ = call("GET /prompts", query={"nextToken": token({"PK": f"USER#{B}", "SK": f"PROMPT#{ulid(1)}"})})

    assert status == 400


@pytest.mark.parametrize("bad", [
    "not base64!",
    token([]),
    token("just a string"),
    token({"PK": f"USER#{A}"}),
    token({"PK": f"USER#{A}", "SK": f"PROMPT#{PROMPT_ID}", "extra": 1}),
    token({"PK": f"USER#{A}", "SK": 7}),
    token({"PK": f"USER#{A}", "SK": "RUN#x"}),
])
def test_malformed_next_token_is_400_not_500(table, bad):
    assert call("GET /prompts", query={"nextToken": bad}) == (400, {"error": "invalid nextToken"})


def test_models_come_back_without_keys(table):
    table.put_item(Item={
        "PK": "CATALOG",
        "SK": "MODEL#nemotron-nano-9b-v2",
        "displayName": "NVIDIA Nemotron Nano 2 (9B)",
        "priceInPer1M": Decimal("0.06"),
        "contextWindow": 128000,
    })

    status, body = call("GET /models")

    assert status == 200
    assert body["models"] == [{
        "modelId": "nemotron-nano-9b-v2",
        "displayName": "NVIDIA Nemotron Nano 2 (9B)",
        "priceInPer1M": 0.06,
        "contextWindow": 128000,
    }]


def test_unknown_route_is_404(table):
    status, _ = call("DELETE /prompts/{id}", path={"id": PROMPT_ID})
    assert status == 404
