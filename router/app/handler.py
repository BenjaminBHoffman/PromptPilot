"""Router Lambda entry point (Plan: Steps 1.6 and 3.1).

Receives SQS messages, one per invocation (batch size 1):
  - ROUTE: validate the prompt, create the item, run the agent, save the recommendation
  - RUN:   check ownership, call the chosen model, save the run

userSub always comes from the message attributes, never the body.
"""


def lambda_handler(event, context):
    failures = []
    for record in event.get("Records", []):
        try:
            handle_record(record)
        except Exception:
            # Returning the ID tells SQS to retry only this message.
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}


def handle_record(record):
    # TODO (Step 1.6): read attributes, validate the body, route by message type.
    raise NotImplementedError("Router skeleton: handle_record not written yet")
