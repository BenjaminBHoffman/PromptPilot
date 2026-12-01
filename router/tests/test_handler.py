from app.handler import lambda_handler


def test_empty_event_has_no_failures():
    assert lambda_handler({"Records": []}, None) == {"batchItemFailures": []}


def test_unhandled_record_is_reported_for_retry():
    event = {"Records": [{"messageId": "m-1", "body": "{}", "messageAttributes": {}}]}
    assert lambda_handler(event, None) == {"batchItemFailures": [{"itemIdentifier": "m-1"}]}
