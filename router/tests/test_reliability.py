"""Reliability tests (Plan: Steps 4.1, 4.2, and 4.4): a retry takes over a stuck
prompt or run, the last attempt marks the job FAILED, failed jobs come back in
seconds, the custom metrics and step logs, and both fault-injection modes."""

import copy
import logging

import pytest

from app import handler
from app.handler import lambda_handler
from helpers import (
    ANSWER,
    AUTO_RUN_KEY,
    PROMPT_ID,
    PROMPT_KEY,
    QUEUE_URL,
    RUN_ID,
    RUN_KEY,
    aws_error,
    delivery,
    emf,
    get,
    logged,
    put_prompt,
    put_run,
    recorded,
    run_event,
    scripted,
    seed_catalog,
)
from conftest import set_body

THROTTLED = aws_error("ThrottlingException", 429)


class FakeSqs:
    def __init__(self):
        self.calls = []

    def change_message_visibility(self, **kwargs):
        self.calls.append(kwargs)


@pytest.fixture
def sqs(monkeypatch):
    fake = FakeSqs()
    monkeypatch.setattr(handler, "_sqs", fake)
    return fake


def failed(event):
    return {"batchItemFailures": [{"itemIdentifier": event["Records"][0]["messageId"]}]}


# ---------- 4.1: a retry takes over a stuck prompt or run ----------


def test_retry_takes_over_a_prompt_stuck_in_routing(table, route_event):
    put_prompt(table, status="ROUTING")  # left by a failed first attempt

    assert lambda_handler(delivery(route_event, 2), None) == {"batchItemFailures": []}

    assert get(table, PROMPT_KEY)["status"] == "RECOMMENDED"


def test_first_delivery_takes_over_a_stale_claim(table, route_event):
    put_prompt(table, status="ROUTING", minutes_ago=10)  # crashed: the timeout is 5 minutes

    lambda_handler(route_event, None)

    assert get(table, PROMPT_KEY)["status"] == "RECOMMENDED"


def test_first_delivery_with_a_fresh_claim_is_a_duplicate(table, route_event, bedrock):
    put_prompt(table, status="ROUTING")  # another attempt is still working on it

    assert lambda_handler(route_event, None) == {"batchItemFailures": []}

    assert get(table, PROMPT_KEY)["status"] == "ROUTING"
    assert bedrock.calls == []


def test_finished_prompt_is_not_routed_again(table, route_event, bedrock):
    put_prompt(table, status="RECOMMENDED")

    lambda_handler(delivery(route_event, 2), None)

    assert get(table, PROMPT_KEY)["recommendation"]["reason"] == "Cheapest model that can summarize."
    assert bedrock.calls == []


def test_retry_takes_over_a_run_stuck_in_running(table, bedrock):
    seed_catalog(table)
    put_prompt(table)
    put_run(table, status="RUNNING")
    bedrock.responses = [ANSWER]

    lambda_handler(delivery(run_event(), 2), None)

    assert get(table, RUN_KEY)["status"] == "DONE"


def test_first_delivery_of_a_running_run_is_a_duplicate(table, bedrock):
    seed_catalog(table)
    put_prompt(table)
    put_run(table, status="RUNNING")

    lambda_handler(run_event(), None)

    assert get(table, RUN_KEY)["status"] == "RUNNING"
    assert bedrock.calls == []


def test_retry_finishes_an_autorun_that_failed(table, route_event, bedrock):
    seed_catalog(table)
    set_body(route_event, autoRun=True)
    scripted(bedrock, *recorded(), THROTTLED, ANSWER)

    assert lambda_handler(route_event, None) == failed(route_event)  # the run's model call throttled
    assert get(table, PROMPT_KEY)["status"] == "RECOMMENDED"
    assert get(table, AUTO_RUN_KEY)["status"] == "RUNNING"

    assert lambda_handler(delivery(route_event, 2), None) == {"batchItemFailures": []}

    assert get(table, AUTO_RUN_KEY)["status"] == "DONE"
    assert len(bedrock.calls) == 5  # the agent ran once; only the model call was retried


# ---------- 4.4: the last attempt, and fast retries ----------


def test_throw_fault_saves_the_prompt_first(table, route_event, monkeypatch, sqs):
    monkeypatch.setenv("FAULT_INJECT", "throw")

    assert lambda_handler(delivery(route_event, 1, from_queue=True), None) == failed(route_event)

    assert get(table, PROMPT_KEY)["status"] == "ROUTING"  # the app shows it while SQS retries
    assert sqs.calls == [{"QueueUrl": QUEUE_URL, "ReceiptHandle": "test-receipt-handle", "VisibilityTimeout": 10}]


def test_three_failed_attempts_mark_the_prompt_failed(table, route_event, monkeypatch, sqs):
    monkeypatch.setenv("FAULT_INJECT", "throw")

    for attempt in (1, 2, 3):
        assert lambda_handler(delivery(route_event, attempt, from_queue=True), None) == failed(route_event)

    prompt = get(table, PROMPT_KEY)
    assert prompt["status"] == "FAILED"
    assert prompt["error"].startswith("Gave up after 3 attempts (RuntimeError)")
    assert [c["VisibilityTimeout"] for c in sqs.calls] == [10, 20, 30]  # then SQS moves it to the DLQ


def test_last_attempt_creates_a_failed_prompt_if_none_was_saved(table, route_event, monkeypatch):
    class TableThatCannotPut:
        def __init__(self, real):
            self.real = real

        def put_item(self, **kwargs):  # DynamoDB refuses the write
            raise aws_error("ProvisionedThroughputExceededException", 400)

        def __getattr__(self, name):
            return getattr(self.real, name)

    real = handler.table()
    monkeypatch.setattr(handler, "_table", TableThatCannotPut(real))

    lambda_handler(delivery(route_event, 3), None)

    prompt = real.get_item(Key=PROMPT_KEY)["Item"]
    assert prompt["status"] == "FAILED"
    assert prompt["createdAt"] == prompt["updatedAt"]


def test_last_attempt_marks_a_run_failed(table, bedrock):
    seed_catalog(table)
    put_prompt(table)
    scripted(bedrock, THROTTLED, THROTTLED, THROTTLED)

    for attempt in (1, 2, 3):
        lambda_handler(delivery(run_event(), attempt), None)

    assert get(table, RUN_KEY)["status"] == "FAILED"
    assert get(table, PROMPT_KEY)["status"] == "RECOMMENDED"  # the recommendation itself was fine


def test_giving_up_never_touches_another_users_run(table):
    put_prompt(table)
    put_run(table, status="RUNNING")  # owned by user-sub-aaaa
    record = run_event(user="user-sub-bbbb")["Records"][0]

    handler.give_up(record, PROMPT_ID, RUN_ID, "Gave up")

    assert get(table, RUN_KEY)["status"] == "RUNNING"


def test_successful_job_leaves_visibility_alone(table, route_event, sqs):
    lambda_handler(delivery(route_event, 1, from_queue=True), None)

    assert sqs.calls == []


def test_failure_handling_never_hides_the_failure(table, route_event, monkeypatch):
    class BrokenSqs:
        def change_message_visibility(self, **kwargs):
            raise RuntimeError("SQS is down")

    monkeypatch.setattr(handler, "_sqs", BrokenSqs())
    monkeypatch.setenv("FAULT_INJECT", "throw")

    assert lambda_handler(delivery(route_event, 1, from_queue=True), None) == failed(route_event)


# ---------- 4.2: metrics and logs ----------


def test_recommendation_emits_agent_metrics(table, route_event, bedrock, capsys):
    seed_catalog(table)
    bedrock.responses = recorded()

    lambda_handler(route_event, None)

    [line] = emf(capsys)
    assert (line["AgentSteps"], line["FallbackUsed"], line["Service"]) == (3, 0, "router")
    [directive] = line["_aws"]["CloudWatchMetrics"]
    assert directive["Namespace"] == "PromptPilot"
    assert directive["Dimensions"] == [["Service"]]
    assert {m["Name"] for m in directive["Metrics"]} == {"AgentSteps", "FallbackUsed"}


def test_fallback_emits_fallback_used(table, route_event, capsys):
    lambda_handler(route_event, None)  # the fake replies in text 6 times

    [line] = emf(capsys)
    assert (line["AgentSteps"], line["FallbackUsed"]) == (6, 1)


def test_failed_attempt_emits_job_failures(table, route_event, monkeypatch, capsys):
    monkeypatch.setenv("FAULT_INJECT", "throw")

    lambda_handler(route_event, None)

    assert [line.get("JobFailures") for line in emf(capsys)] == [1]


def test_each_agent_step_is_logged(table, route_event, bedrock, caplog):
    caplog.set_level(logging.INFO)
    seed_catalog(table)
    bedrock.responses = recorded()

    lambda_handler(route_event, None)

    steps = logged(caplog, "agent_step")
    assert [(s["step"], s["tool"], s["ok"]) for s in steps] == [
        (1, "get_candidate_models", True),
        (2, "estimate_cost", True),
        (3, "submit_recommendation", True),
    ]
    assert all(s["promptId"] == PROMPT_ID and isinstance(s["ms"], int) for s in steps)


def test_failed_attempt_is_logged_with_its_number(table, route_event, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    monkeypatch.setenv("FAULT_INJECT", "throw")

    lambda_handler(delivery(route_event, 2), None)

    [entry] = logged(caplog, "attempt_failed")
    assert (entry["promptId"], entry["attempt"], entry["error"]) == (PROMPT_ID, 2, "RuntimeError")


# ---------- 4.4: bad_model ----------


def test_bad_model_fault_forces_the_fallback(table, route_event, bedrock, monkeypatch):
    monkeypatch.setenv("FAULT_INJECT", "bad_model")
    seed_catalog(table)
    responses = recorded()
    bedrock.responses = responses + [copy.deepcopy(responses[-1])]  # the agent tries again

    lambda_handler(route_event, None)

    prompt = get(table, PROMPT_KEY)
    assert prompt["usedFallback"] is True
    assert prompt["recommendation"]["modelId"] == "nemotron-nano-9b-v2"  # the rule for a short "cheapest" prompt
    submits = [s["summary"] for s in prompt["agentTrace"] if s["tool"] == "submit_recommendation"]
    assert len(submits) == 2 and all(s.startswith("invalid: model_id must be one of") for s in submits)
