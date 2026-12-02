"""Agent tools (Plan: Step 2.1).

get_candidate_models, estimate_cost, get_recent_prompts, submit_recommendation.
The Router, not the model, supplies userSub to every tool.
"""

import os
import time

import boto3
from boto3.dynamodb.conditions import Key

from app import fallback

GET_CANDIDATE_MODELS = {
    "toolSpec": {
        "name": "get_candidate_models",
        "description": "List the models you can recommend. Call this first.",
        "inputSchema": {"json": {"type": "object", "properties": {}}},
    }
}

ESTIMATE_COST = {
    "toolSpec": {
        "name": "estimate_cost",
        "description": "Estimate the prompt's cost and speed on each model. Call this before deciding.",
        "inputSchema": {
            "json": {
                "type": "object",
                "properties": {
                    "model_ids": {"type": "array", "items": {"type": "string"}}
                },
                "required": ["model_ids"],
            }
        },
    }
}

GET_RECENT_PROMPTS = {
    "toolSpec": {
        "name": "get_recent_prompts",
        "description": "Get the category and chosen model of the user's recent prompts.",
        "inputSchema": {
            "json": {
                "type": "object",
                "properties": {"limit": {"type": "integer", "maximum": 10}},
                "required": ["limit"],
            }
        },
    }
}

SUBMIT_RECOMMENDATION = {
    "toolSpec": {
        "name": "submit_recommendation",
        "description": "Submit your final model recommendation. Call this exactly once, last.",
        "inputSchema": {
            "json": {
                "type": "object",
                "properties": {
                    "model_id": {"type": "string"},
                    "reason": {"type": "string", "maxLength": 400},
                    "alternatives": {
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 2,
                        "maxItems": 2,
                    },
                    "category": {
                        "type": "string",
                        "enum": [
                            "summarize",
                            "rewrite",
                            "qa",
                            "coding",
                            "reasoning",
                            "creative",
                            "other",
                        ],
                    },
                },
                "required": ["model_id", "reason", "alternatives", "category"],
            }
        },
    }
}

ALL_TOOLS = [
    GET_CANDIDATE_MODELS,
    ESTIMATE_COST,
    GET_RECENT_PROMPTS,
    SUBMIT_RECOMMENDATION,
]

# ---------------------------------------------------------------------------
# What the Router does when the agent calls a tool. Each tool takes
# (tool_input, prompt_item, user_sub) and returns a dict that goes back to
# the model as a toolResult "json" block. Model IDs are catalog slugs (the
# part after "MODEL#"), the same IDs fallback.py uses.
# ---------------------------------------------------------------------------

CATALOG_TTL_SECONDS = 300
MAX_RECENT_PROMPTS = GET_RECENT_PROMPTS["toolSpec"]["inputSchema"]["json"][
    "properties"
]["limit"]["maximum"]
CHARS_PER_TOKEN = 4  # rough count; the image has no tokenizer
# Assumed output length by prompt type (types come from fallback.categorize).
OUTPUT_TOKENS = {"general": 300, "long": 600, "coding": 1000}

_SUBMIT_PROPS = SUBMIT_RECOMMENDATION["toolSpec"]["inputSchema"]["json"]["properties"]
CATEGORIES = _SUBMIT_PROPS["category"]["enum"]
MAX_REASON_CHARS = _SUBMIT_PROPS["reason"]["maxLength"]

_table = None
_catalog = None
_catalog_loaded_at = 0.0


def table():
    """Create the DynamoDB table handle on first use (lets tests mock AWS)."""
    global _table
    if _table is None:
        _table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    return _table


def load_catalog():
    """Return {model_id: model} from DynamoDB, cached for 5 minutes."""
    global _catalog, _catalog_loaded_at
    expired = time.monotonic() - _catalog_loaded_at > CATALOG_TTL_SECONDS
    if _catalog is None or expired:
        items = table().query(KeyConditionExpression=Key("PK").eq("CATALOG"))["Items"]
        _catalog = {}
        for item in items:
            model_id = item["SK"].removeprefix("MODEL#")
            # float/int/list turn DynamoDB Decimals and sets into plain JSON.
            _catalog[model_id] = {
                "model_id": model_id,
                "name": item["displayName"],
                "size": item["parameters"],
                "context_window": int(item["contextWindow"]),
                "price_in_per_1m": float(item["priceInPer1M"]),
                "price_out_per_1m": float(item["priceOutPer1M"]),
                "speed": item["speedTier"],
                "strengths": list(item.get("strengths", [])),
            }
        _catalog_loaded_at = time.monotonic()
    return _catalog


def get_candidate_models(tool_input, prompt_item, user_sub):
    return {"models": list(load_catalog().values())}


def estimate_cost(tool_input, prompt_item, user_sub):
    catalog = load_catalog()
    text = prompt_item["text"]
    input_tokens = max(1, len(text) // CHARS_PER_TOKEN)
    output_tokens = OUTPUT_TOKENS[fallback.categorize(text)]

    model_ids = tool_input.get("model_ids")
    if not isinstance(model_ids, list) or not model_ids:
        model_ids = list(catalog)

    estimates = []
    for model_id in model_ids:
        model = catalog.get(str(model_id))
        if model is None:
            estimates.append(
                {"model_id": str(model_id), "error": "not in get_candidate_models"}
            )
            continue
        cost = (
            input_tokens * model["price_in_per_1m"]
            + output_tokens * model["price_out_per_1m"]
        ) / 1_000_000
        estimates.append(
            {
                "model_id": model["model_id"],
                "estimated_cost_usd": round(cost, 6),
                "speed": model["speed"],
            }
        )
    return {
        "input_tokens": input_tokens,
        "assumed_output_tokens": output_tokens,
        "estimates": estimates,
    }


def get_recent_prompts(tool_input, prompt_item, user_sub):
    """user_sub comes from the Router (SQS message attribute), never the model."""
    try:
        limit = int(tool_input.get("limit", 5))
    except (TypeError, ValueError):
        limit = 5
    limit = max(1, min(limit, MAX_RECENT_PROMPTS))

    items = table().query(
        KeyConditionExpression=Key("PK").eq(f"USER#{user_sub}")
        & Key("SK").begins_with("PROMPT#"),
        ScanIndexForward=False,  # newest first (ULIDs sort by time)
        Limit=limit + 1,  # one extra: the current prompt is still ROUTING
    )["Items"]

    # Only category and model go back to the agent, never other prompts' text.
    recent = [
        {
            "category": item.get("category"),
            "model_id": item["recommendation"]["modelId"],
        }
        for item in items
        if "recommendation" in item
    ]
    return {"recent_prompts": recent[:limit]}


# The agent loop runs these with TOOLS[name](tool_input, prompt_item, user_sub).
# submit_recommendation isn't here: the loop checks it with validate_submission.
TOOLS = {
    "get_candidate_models": get_candidate_models,
    "estimate_cost": estimate_cost,
    "get_recent_prompts": get_recent_prompts,
}


def validate_submission(submission):
    """Check submit_recommendation input against its schema and the catalog.

    Returns (ok, error). The error text goes back to the model for its one retry.
    """
    catalog = load_catalog()
    valid_ids = sorted(catalog)
    if not isinstance(submission, dict):
        return False, "input must be an object"

    model_id = submission.get("model_id")
    if not isinstance(model_id, str) or model_id not in catalog:
        return False, f"model_id must be one of {valid_ids}"

    reason = submission.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        return False, "reason is required"
    if len(reason) > MAX_REASON_CHARS:
        return False, f"reason must be at most {MAX_REASON_CHARS} characters"

    alternatives = submission.get("alternatives")
    if (
        not isinstance(alternatives, list)
        or len(alternatives) != 2
        or not all(isinstance(a, str) and a in catalog for a in alternatives)
        or len({model_id, *alternatives}) != 3
    ):
        return False, (
            f"alternatives must be 2 different model ids from {valid_ids}, "
            "not including model_id"
        )

    if submission.get("category") not in CATEGORIES:
        return False, f"category must be one of {CATEGORIES}"

    return True, None
