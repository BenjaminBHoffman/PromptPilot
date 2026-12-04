"""Read-only Lambda for the GET routes (Plan: Step 1.5).

GET /prompts          the caller's prompts, newest first (?nextToken= for more)
GET /prompts/{id}     one prompt plus its runs
GET /models           the model catalog
GET /health           200 if the API is up (no auth)

The caller's sub comes only from event.requestContext.authorizer.jwt.claims.sub.
Anything outside the caller's partition returns 404.
"""
import base64
import json
import os
import re
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key

ULID_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
PAGE_SIZE = 20

_table = None


def table():
    global _table
    if _table is None:
        _table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    return _table


def lambda_handler(event, context):
    route = event.get("routeKey", "")
    if route == "GET /health":
        return response(200, {"status": "ok"})

    sub = caller_sub(event)
    if not sub:
        return response(401, {"error": "unauthorized"})

    if route == "GET /prompts":
        return list_prompts(sub, (event.get("queryStringParameters") or {}).get("nextToken"))
    if route == "GET /prompts/{id}":
        return get_prompt(sub, (event.get("pathParameters") or {}).get("id", ""))
    if route == "GET /models":
        return list_models()
    return response(404, {"error": "not found"})


def caller_sub(event):
    claims = event.get("requestContext", {}).get("authorizer", {}).get("jwt", {}).get("claims", {})
    return claims.get("sub")


def list_prompts(sub, next_token):
    args = {
        "KeyConditionExpression": Key("PK").eq(f"USER#{sub}") & Key("SK").begins_with("PROMPT#"),
        "ScanIndexForward": False,
        "Limit": PAGE_SIZE,
        "ProjectionExpression": "SK, preference, #s, category, recommendation, usedFallback, createdAt, #e",
        "ExpressionAttributeNames": {"#s": "status", "#e": "error"},
    }
    if next_token:
        try:
            start = json.loads(base64.urlsafe_b64decode(next_token.encode()))
        except ValueError:
            return response(400, {"error": "invalid nextToken"})
        # Tokens only work for their owner, and must be a real key: anything
        # else would reach DynamoDB and come back as a 500 (Step 5.1).
        if (
            not isinstance(start, dict)
            or set(start) != {"PK", "SK"}
            or start["PK"] != f"USER#{sub}"
            or not isinstance(start["SK"], str)
            or not start["SK"].startswith("PROMPT#")
        ):
            return response(400, {"error": "invalid nextToken"})
        args["ExclusiveStartKey"] = start

    result = table().query(**args)
    body = {"prompts": [public_prompt(i) for i in result.get("Items", [])]}
    if "LastEvaluatedKey" in result:
        body["nextToken"] = base64.urlsafe_b64encode(json.dumps(result["LastEvaluatedKey"]).encode()).decode()
    return response(200, body)


def get_prompt(sub, prompt_id):
    if not ULID_RE.match(prompt_id):
        return response(404, {"error": "not found"})

    item = table().get_item(Key={"PK": f"USER#{sub}", "SK": f"PROMPT#{prompt_id}"}).get("Item")
    if not item:
        return response(404, {"error": "not found"})

    runs = table().query(
        KeyConditionExpression=Key("PK").eq(f"PROMPT#{prompt_id}") & Key("SK").begins_with("RUN#"),
    ).get("Items", [])
    prompt = public_prompt(item)
    prompt["runs"] = [public_run(r) for r in runs if r.get("ownerSub") == sub]
    return response(200, prompt)


def list_models():
    items = table().query(KeyConditionExpression=Key("PK").eq("CATALOG")).get("Items", [])
    models = [{k: v for k, v in i.items() if k not in ("PK", "SK")} | {"modelId": i["SK"].removeprefix("MODEL#")} for i in items]
    return response(200, {"models": models})


def public_prompt(item):
    out = {k: v for k, v in item.items() if k not in ("PK", "SK")}
    out["promptId"] = item["SK"].removeprefix("PROMPT#")
    return out


def public_run(item):
    out = {k: v for k, v in item.items() if k not in ("PK", "SK", "ownerSub")}
    out["runId"] = item["SK"].removeprefix("RUN#")
    return out


def to_json(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    raise TypeError(f"not serializable: {type(value)}")


def response(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, default=to_json),
    }
