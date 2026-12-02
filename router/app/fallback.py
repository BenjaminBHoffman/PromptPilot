"""Rule-based recommendation (Plan: Step 2.3).

Used when the agent hits the step cap or returns invalid output twice.
The agent loop marks the item usedFallback = true when this runs.

Model IDs are the catalog slugs: the part after "MODEL#" in catalog.json.
"""

NEMOTRON = "nemotron-nano-9b-v2"
QWEN_NEXT = "qwen3-next-80b"
QWEN_CODER = "qwen3-coder-next"
GPT_OSS = "gpt-oss-120b"
DEEPSEEK = "deepseek-v3.2"

ALL_MODELS = [NEMOTRON, QWEN_NEXT, QWEN_CODER, GPT_OSS, DEEPSEEK]

LONG_PROMPT_CHARS = 2000

CODING_HINTS = (
    "```",
    "def ",
    "function",
    "class ",
    "import ",
    "code",
    "bug",
    "error",
    "stack trace",
    "python",
    "javascript",
    "typescript",
    "java ",
    "sql",
    "regex",
)

# preference -> (short prompt, long or coding prompt), from the plan's table:
#   cheapest      smallest model   | smallest model with enough context
#   fastest       fastest tier     | fastest tier
#   best_quality  largest model    | largest model
#   balanced      mid-size model   | largest model
# Every catalog model has a 128,000-token context window and prompts are at
# most 32,000 characters, so the smallest model always has enough context.
RULES = {
    "cheapest": (NEMOTRON, NEMOTRON),
    "fastest": (NEMOTRON, QWEN_NEXT),  # both are speedTier "fast"
    "balanced": (QWEN_NEXT, DEEPSEEK),
    "best_quality": (DEEPSEEK, DEEPSEEK),
}


def categorize(text):
    lowered = text.lower()
    if any(hint in lowered for hint in CODING_HINTS):
        return "coding"
    if len(text) > LONG_PROMPT_CHARS:
        return "long"
    return "general"


def recommend(preference, text):
    """Return a recommendation dict for a preference and prompt text."""
    short_model, long_or_coding_model = RULES[preference]
    category = categorize(text)
    model_id = short_model if category == "general" else long_or_coding_model

    alternatives = [m for m in ALL_MODELS if m != model_id][:2]
    reason = (
        f"Rule-based choice for a {category} prompt with preference '{preference}'."
    )
    return {
        "modelId": model_id,
        "reason": reason,
        "alternatives": alternatives,
        "category": category,
    }
