"""Custom CloudWatch metrics in Embedded Metric Format (Plan: Step 4.2).

emit() prints one EMF line to stdout. CloudWatch Logs turns it into data
points in the PromptPilot namespace, so it needs no API call and no extra IAM
permission. These lines skip the logging module on purpose: Lambda's Python
logger puts "[INFO] <time> <request id>" in front of every line, and
CloudWatch only reads EMF from lines that are pure JSON.

Metrics (all with the dimension Service=router):
  AgentSteps    steps in each recommendation's agent trace
  FallbackUsed  1 when the rule-based fallback made the recommendation, else 0,
                so its Average over a period is the fallback rate
  JobFailures   1 for each failed attempt at an SQS job (the handler catches
                these, so Lambda's own Errors metric never counts them)
"""

import json
import time

NAMESPACE = "PromptPilot"
DIMENSIONS = {"Service": "router"}


def emit(**values):
    """Publish one data point per keyword, e.g. emit(AgentSteps=3, FallbackUsed=0)."""
    document = {
        "_aws": {
            "Timestamp": int(time.time() * 1000),
            "CloudWatchMetrics": [
                {
                    "Namespace": NAMESPACE,
                    "Dimensions": [list(DIMENSIONS)],
                    "Metrics": [{"Name": name, "Unit": "Count"} for name in values],
                }
            ],
        },
        **DIMENSIONS,
        **values,
    }
    print(json.dumps(document), flush=True)
