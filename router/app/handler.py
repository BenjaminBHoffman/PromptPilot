"""Router Lambda entry point (Plan: Steps 1.6 and 3.1).

One SQS message per invocation (batch size 1). Message attributes, set by
API Gateway, carry the trusted values:
  type     ROUTE or RUN
  userSub  the caller's Cognito sub (never trust a userSub in the body)
  promptId RUN only, from the URL path

ROUTE: validate, create the prompt item, run the agent (Phase 2), and save
its recommendation and trace. The agent falls back to the rule-based
recommendation if it hits the step cap or submits invalid output twice.
RUN: Phase 3.
"""

import json
import logging
import os
import re
from datetime import datetime, timezone

import boto3
from botocore.exceptions import ClientError

from app import agent, fallback

logger = logging.getLogger()
logger.setLevel(logging.INFO)

ULID_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
PREFERENCES = set(fallback.RULES)
MAX_TEXT_CHARS = 32000

_table = None


def table():
    """Create the DynamoDB table handle on first use (lets tests mock AWS)."""
    global _table
    if _table is None:
        _table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    return _table


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log(**fields):
    """One JSON line per event. Never log prompt text or responses."""
    logger.info(json.dumps(fields))


def lambda_handler(event, context):
    failures = []
    for record in event.get("Records", []):
        try:
            handle_record(record)
        except Exception:
            logger.exception("record failed, will retry")
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}


def attribute(record, name):
    attr = record.get("messageAttributes", {}).get(name)
    return attr.get("stringValue") if attr else None


def handle_record(record):
    msg_type = attribute(record, "type")
    user_sub = attribute(record, "userSub")
    log(
        event="received",
        messageId=record.get("messageId"),
        type=msg_type,
        hasUserSub=bool(user_sub),
    )

    if not user_sub:
        log(event="dropped", reason="missing userSub attribute")
        return

    if msg_type == "ROUTE":
        handle_route(record, user_sub)
    elif msg_type == "RUN":
        log(event="dropped", reason="RUN not implemented until Phase 3")
    else:
        log(event="dropped", reason="unknown type")


def validate_route(body):
    """Return (promptId or None, error or None)."""
    if not isinstance(body, dict):
        return None, "body must be a JSON object"
    prompt_id = body.get("promptId")
    if not isinstance(prompt_id, str) or not ULID_RE.match(prompt_id):
        return None, "promptId must be a ULID"
    text = body.get("text")
    if not isinstance(text, str) or not text.strip():
        return prompt_id, "text is required"
    if len(text) > MAX_TEXT_CHARS:
        return prompt_id, f"text is longer than {MAX_TEXT_CHARS} characters"
    if body.get("preference") not in PREFERENCES:
        return prompt_id, f"preference must be one of {sorted(PREFERENCES)}"
    if "autoRun" in body and not isinstance(body["autoRun"], bool):
        return prompt_id, "autoRun must be true or false"
    return prompt_id, None


def handle_route(record, user_sub):
    if os.environ.get("FAULT_INJECT") == "throw":
        raise RuntimeError("FAULT_INJECT=throw")

    try:
        body = json.loads(record.get("body") or "")
    except json.JSONDecodeError:
        body = None

    prompt_id, error = validate_route(body)
    if error:
        if prompt_id:
            put_failed_prompt(user_sub, prompt_id, error)
        log(event="invalid", promptId=prompt_id, error=error)
        return  # bad input is never retried

    key = {"PK": f"USER#{user_sub}", "SK": f"PROMPT#{prompt_id}"}
    timestamp = now()
    item = {
        **key,
        "text": body["text"],
        "preference": body["preference"],
        "autoRun": body.get("autoRun", False),
        "status": "ROUTING",
        "agentTrace": [],
        "createdAt": timestamp,
        "updatedAt": timestamp,
    }
    try:
        table().put_item(Item=item, ConditionExpression="attribute_not_exists(SK)")
    except ClientError as err:
        if err.response["Error"]["Code"] == "ConditionalCheckFailedException":
            log(event="duplicate", promptId=prompt_id)
            return
        raise

    recommendation, trace, used_fallback = agent.run_agent(item, user_sub)
    table().update_item(
        Key=key,
        UpdateExpression=(
            "SET #s = :done, recommendation = :rec, category = :cat,"
            " agentTrace = :trace, usedFallback = :fb, updatedAt = :t"
        ),
        ConditionExpression="#s = :routing",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={
            ":done": "RECOMMENDED",
            ":routing": "ROUTING",
            ":rec": recommendation,
            ":cat": recommendation["category"],
            ":trace": trace,
            ":fb": used_fallback,
            ":t": now(),
        },
    )
    log(
        event="recommended",
        promptId=prompt_id,
        modelId=recommendation["modelId"],
        usedFallback=used_fallback,
        agentSteps=len(trace),
    )


def put_failed_prompt(user_sub, prompt_id, error):
    timestamp = now()
    try:
        table().put_item(
            Item={
                "PK": f"USER#{user_sub}",
                "SK": f"PROMPT#{prompt_id}",
                "status": "FAILED",
                "error": error,
                "createdAt": timestamp,
                "updatedAt": timestamp,
            },
            ConditionExpression="attribute_not_exists(SK)",
        )
    except ClientError as err:
        if err.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
