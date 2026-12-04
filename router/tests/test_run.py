"""RUN handling tests (Plan: Steps 3.1 and 5.1). The model call is faked, so no
tokens are spent. fixtures/sqs-run-event.json has user-sub-aaaa run the prompt
from fixtures/sqs-route-event.json."""

from decimal import Decimal

from app.handler import lambda_handler
from helpers import ANSWER, RUN_KEY, aws_error, get, put_prompt, run_event, scripted, seed_catalog


def test_run_on_the_recommended_model_saves_the_result(table, bedrock):
    seed_catalog(table)
    put_prompt(table)
    bedrock.responses = [ANSWER]

    assert lambda_handler(run_event(), None) == {"batchItemFailures": []}

    run = get(table, RUN_KEY)
    assert run["status"] == "DONE"
    assert run["modelId"] == "nemotron-nano-9b-v2"
    assert run["ownerSub"] == "user-sub-aaaa"
    assert run["response"] == "Two sentences."  # the reasoning before </think> is dropped
    assert (run["inputTokens"], run["outputTokens"]) == (100, 50)
    assert run["costUsd"] == Decimal("0.0000175")  # (100 x 0.06 + 50 x 0.23) / 1M
    assert bedrock.calls[0]["modelId"] == "nvidia.nemotron-nano-9b-v2"
    assert bedrock.calls[0]["system"] == [{"text": "/no_think"}]


def test_run_on_an_override_model(table, bedrock):
    seed_catalog(table)
    put_prompt(table)
    bedrock.responses = [ANSWER]

    lambda_handler(run_event(modelId="deepseek-v3.2"), None)

    assert get(table, RUN_KEY)["modelId"] == "deepseek-v3.2"
    assert bedrock.calls[0]["modelId"] == "deepseek.v3.2"
    assert "system" not in bedrock.calls[0]  # only Nemotron gets /no_think


def test_run_for_another_users_prompt_is_discarded(table, bedrock):
    seed_catalog(table)
    put_prompt(table)  # belongs to user-sub-aaaa

    assert lambda_handler(run_event(user="user-sub-bbbb"), None) == {"batchItemFailures": []}

    assert get(table, RUN_KEY) is None
    assert bedrock.calls == []


def test_run_ignores_a_user_sub_in_the_body(table, bedrock):
    seed_catalog(table)
    put_prompt(table)

    lambda_handler(run_event(user="user-sub-bbbb", userSub="user-sub-aaaa"), None)

    assert get(table, RUN_KEY) is None
    assert bedrock.calls == []


def test_run_before_the_recommendation_fails(table, bedrock):
    seed_catalog(table)
    put_prompt(table, status="ROUTING")

    lambda_handler(run_event(), None)

    run = get(table, RUN_KEY)
    assert (run["status"], run["error"]) == ("FAILED", "prompt not ready")
    assert bedrock.calls == []


def test_unknown_model_fails_the_run(table, bedrock):
    seed_catalog(table)
    put_prompt(table)

    lambda_handler(run_event(modelId="gpt-5-ultra"), None)

    run = get(table, RUN_KEY)
    assert (run["status"], run["error"]) == ("FAILED", "unknown modelId")
    assert bedrock.calls == []


def test_bad_run_id_is_dropped(table, bedrock):
    seed_catalog(table)
    put_prompt(table)

    assert lambda_handler(run_event(runId="not-a-ulid"), None) == {"batchItemFailures": []}

    assert table.scan()["Count"] == 6  # the 5 catalog models and the prompt: no run
    assert bedrock.calls == []


def test_duplicate_delivery_calls_the_model_once(table, bedrock):
    seed_catalog(table)
    put_prompt(table)
    bedrock.responses = [ANSWER, ANSWER]

    lambda_handler(run_event(), None)
    lambda_handler(run_event(), None)

    assert len(bedrock.calls) == 1
    assert get(table, RUN_KEY)["status"] == "DONE"


def test_model_error_fails_the_run_without_a_retry(table, bedrock):
    seed_catalog(table)
    put_prompt(table)
    scripted(bedrock, aws_error("AccessDeniedException", 403))

    assert lambda_handler(run_event(), None) == {"batchItemFailures": []}

    run = get(table, RUN_KEY)
    assert run["status"] == "FAILED"
    assert run["error"].startswith("AccessDeniedException")


def test_throttling_is_retried(table, bedrock):
    seed_catalog(table)
    put_prompt(table)
    scripted(bedrock, aws_error("ThrottlingException", 429))
    event = run_event()

    result = lambda_handler(event, None)

    assert result == {"batchItemFailures": [{"itemIdentifier": event["Records"][0]["messageId"]}]}
    assert get(table, RUN_KEY)["status"] == "RUNNING"  # the retry takes it over (test_reliability.py)
