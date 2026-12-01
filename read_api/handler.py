"""Read-only Lambda for the GET routes (Plan: Step 1.5).

GET /prompts, GET /prompts/{id}, GET /models, GET /health.
The caller's sub comes only from event.requestContext.authorizer.jwt.claims.sub.
"""
import json


def lambda_handler(event, context):
    route = event.get("routeKey", "")
    if route == "GET /health":
        return _response(200, {"status": "ok"})
    # TODO (Step 1.5): GET /prompts, GET /prompts/{id}, GET /models
    return _response(501, {"error": f"{route} not implemented yet"})


def _response(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }
