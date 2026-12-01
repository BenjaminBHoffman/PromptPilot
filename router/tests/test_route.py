import json

from app.handler import lambda_handler
from conftest import set_body

KEY = {"PK": "USER#user-sub-aaaa", "SK": "PROMPT#01JD8X4K9QZ7Y6W5V4T3S2R1P0"}


def test_empty_event_has_no_failures():
    assert lambda_handler({"Records": []}, None) == {"batchItemFailures": []}


def test_route_saves_recommendation(table, route_event):
    assert lambda_handler(route_event, None) == {"batchItemFailures": []}

    item = table.get_item(Key=KEY)["Item"]
    assert item["status"] == "RECOMMENDED"
    assert item["recommendation"]["modelId"] == "nemotron-nano-9b-v2"
    assert len(item["recommendation"]["alternatives"]) == 2
    assert item["usedFallback"] is True


def test_duplicate_delivery_is_harmless(table, route_event):
    lambda_handler(route_event, None)
    assert lambda_handler(route_event, None) == {"batchItemFailures": []}
    assert table.scan()["Count"] == 1


def test_user_sub_comes_from_attributes_not_body(table, route_event):
    set_body(route_event, userSub="attacker-sub")
    lambda_handler(route_event, None)

    assert table.get_item(Key=KEY).get("Item") is not None
    assert table.get_item(Key={**KEY, "PK": "USER#attacker-sub"}).get("Item") is None


def test_missing_user_sub_is_dropped(table, route_event):
    del route_event["Records"][0]["messageAttributes"]["userSub"]
    assert lambda_handler(route_event, None) == {"batchItemFailures": []}
    assert table.scan()["Count"] == 0


def test_invalid_preference_marks_failed(table, route_event):
    set_body(route_event, preference="free")
    assert lambda_handler(route_event, None) == {"batchItemFailures": []}

    item = table.get_item(Key=KEY)["Item"]
    assert item["status"] == "FAILED"
    assert "preference" in item["error"]


def test_bad_prompt_id_is_dropped(table, route_event):
    set_body(route_event, promptId="not-a-ulid")
    assert lambda_handler(route_event, None) == {"batchItemFailures": []}
    assert table.scan()["Count"] == 0


def test_fault_injection_requests_retry(table, route_event, monkeypatch):
    monkeypatch.setenv("FAULT_INJECT", "throw")
    result = lambda_handler(route_event, None)
    assert result == {"batchItemFailures": [{"itemIdentifier": route_event["Records"][0]["messageId"]}]}
