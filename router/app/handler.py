"""Router Lambda entry point (Plan: Steps 1.6 and 3.1).

One SQS message per invocation (batch size 1). Message attributes, set by
API Gateway, carry the trusted values:
  type     ROUTE or RUN
  userSub  the caller's Cognito sub (never trust a userSub in the body)
  promptId RUN only, from the URL path

ROUTE: validate, create the prompt item, run the agent (Phase 2), and save
its recommendation and trace. The agent falls back to the rule-based
recommendation if it hits the step cap or submits invalid output twice.
If the prompt has autoRun, it then runs the recommended model.

RUN (Phase 3): check the prompt belongs to the caller and is RECOMMENDED,
create the run item, call the model, and save the response, tokens,
latency, and cost. Body: {"runId": "<ULID>", "modelId": "<optional catalog id>"};
without modelId it runs the recommended model.
"""

import json
import logging
import os
import re
import secrets
import time
from datetime import datetime, timezone
from decimal import Decimal

import boto3
from botocore.exceptions import ClientError

from app import agent, fallback, tools

logger = logging.getLogger()
logger.setLevel(logging.INFO)

ULID_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
PREFERENCES = set(fallback.RULES)
MAX_TEXT_CHARS = 32000
RUN_MAX_TOKENS = 1024  # below every catalog model's limit (gpt-oss-120b allows 16,384)
NEMOTRON = "nvidia.nemotron-nano-9b-v2"  # gets "/no_think" as its system prompt
ULID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"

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
        handle_run(record, user_sub)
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
    # Estimated cost for the recommendation card, from the same tool the agent uses.
    estimate = tools.estimate_cost(
        {"model_ids": [recommendation["modelId"]]}, item, user_sub
    )["estimates"][0]
    if "estimated_cost_usd" in estimate:
        recommendation["estimatedCostUsd"] = Decimal(str(estimate["estimated_cost_usd"]))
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

    if item["autoRun"]:
        start_run(prompt_id, item["text"], new_ulid(), user_sub, recommendation["modelId"])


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


def handle_run(record, user_sub):
    prompt_id = attribute(record, "promptId")  # from the URL path, set by API Gateway
    try:
        body = json.loads(record.get("body") or "")
    except json.JSONDecodeError:
        body = None
    run_id = body.get("runId") if isinstance(body, dict) else None
    if not isinstance(run_id, str) or not ULID_RE.match(run_id):
        log(event="invalid", promptId=prompt_id, error="runId must be a ULID")
        return  # bad input is never retried

    # 1. Ownership check: the prompt must be under the caller's own USER# key.
    prompt = None
    if isinstance(prompt_id, str) and ULID_RE.match(prompt_id):
        key = {"PK": f"USER#{user_sub}", "SK": f"PROMPT#{prompt_id}"}
        prompt = table().get_item(Key=key).get("Item")
    if not prompt:
        log(event="dropped", reason="prompt not found for caller", runId=run_id)
        return

    # 2. Ready check.
    if prompt["status"] != "RECOMMENDED":
        put_run(prompt_id, run_id, user_sub, None, "FAILED", "prompt not ready")
        log(event="run_failed", promptId=prompt_id, runId=run_id, error="prompt not ready")
        return

    model_id = body.get("modelId") or prompt["recommendation"]["modelId"]
    start_run(prompt_id, prompt["text"], run_id, user_sub, model_id)


def start_run(prompt_id, text, run_id, user_sub, model_id):
    """Steps 3-5: create the run item, call the model, save the result."""
    model = None
    if isinstance(model_id, str):
        catalog_key = {"PK": "CATALOG", "SK": f"MODEL#{model_id}"}
        model = table().get_item(Key=catalog_key).get("Item")
    if not model:
        put_run(prompt_id, run_id, user_sub, None, "FAILED", "unknown modelId")
        log(event="run_failed", promptId=prompt_id, runId=run_id, error="unknown modelId")
        return

    # 3. Create the run. A duplicate delivery stops here.
    if not put_run(prompt_id, run_id, user_sub, model_id, "RUNNING"):
        log(event="duplicate", promptId=prompt_id, runId=run_id)
        return

    # 4. Call the model.
    request = {
        "modelId": model["bedrockModelId"],
        "messages": [{"role": "user", "content": [{"text": text}]}],
        "inferenceConfig": {"maxTokens": RUN_MAX_TOKENS},
    }
    if model["bedrockModelId"] == NEMOTRON:
        request["system"] = [{"text": "/no_think"}]
    key = {"PK": f"PROMPT#{prompt_id}", "SK": f"RUN#{run_id}"}
    started = time.monotonic()
    try:
        resp = agent.bedrock().converse(**request)
    except ClientError as err:
        status = err.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
        if err.response["Error"]["Code"] == "ThrottlingException" or status >= 500:
            raise  # SQS retries throttling and 5xx
        error = f"{err.response['Error']['Code']}: {err.response['Error'].get('Message', '')}"
        finish_run(key, "FAILED", {"error": error[:300]})
        log(event="run_failed", promptId=prompt_id, runId=run_id, error=err.response["Error"]["Code"])
        return
    latency_ms = int((time.monotonic() - started) * 1000)

    # Keep only the answer: drop reasoning blocks and anything before </think>.
    content = resp["output"]["message"]["content"]
    answer = "".join(block["text"] for block in content if "text" in block)
    answer = answer.rsplit("</think>", 1)[-1].strip()

    # 5. Save the result. Output tokens include any reasoning, which is billed.
    usage = resp["usage"]
    cost = (
        usage["inputTokens"] * Decimal(str(model["priceInPer1M"]))
        + usage["outputTokens"] * Decimal(str(model["priceOutPer1M"]))
    ) / 1_000_000
    finish_run(
        key,
        "DONE",
        {
            "response": answer,
            "inputTokens": usage["inputTokens"],
            "outputTokens": usage["outputTokens"],
            "latencyMs": latency_ms,
            "costUsd": round(cost, 8),
        },
    )
    log(event="run_done", promptId=prompt_id, runId=run_id, modelId=model_id, ms=latency_ms)


def put_run(prompt_id, run_id, user_sub, model_id, status, error=None):
    """Create the run item. Returns False if it already exists."""
    timestamp = now()
    item = {
        "PK": f"PROMPT#{prompt_id}",
        "SK": f"RUN#{run_id}",
        "ownerSub": user_sub,
        "status": status,
        "createdAt": timestamp,
        "updatedAt": timestamp,
    }
    if model_id:
        item["modelId"] = model_id
    if error:
        item["error"] = error
    try:
        table().put_item(Item=item, ConditionExpression="attribute_not_exists(SK)")
    except ClientError as err:
        if err.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        return False
    return True


def finish_run(key, status, fields):
    """Move a RUNNING run to DONE or FAILED and set the given fields."""
    names = {"#s": "status"}
    values = {":s": status, ":running": "RUNNING", ":t": now()}
    sets = ["#s = :s", "updatedAt = :t"]
    for i, (name, value) in enumerate(fields.items()):
        names[f"#f{i}"] = name  # placeholders, since "response" and "error" are reserved words
        values[f":f{i}"] = value
        sets.append(f"#f{i} = :f{i}")
    table().update_item(
        Key=key,
        UpdateExpression="SET " + ", ".join(sets),
        ConditionExpression="#s = :running",
        ExpressionAttributeNames=names,
        ExpressionAttributeValues=values,
    )


def new_ulid():
    """A ULID for autoRun runs: 48-bit milliseconds + 80 random bits."""
    value = (int(time.time() * 1000) << 80) | secrets.randbits(80)
    return "".join(ULID_ALPHABET[(value >> shift) & 31] for shift in range(125, -1, -5))
