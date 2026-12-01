# Async routing (Owner: Ben for queues, Charlie for the Router. Plan: Steps 1.3 and 1.6)

resource "aws_sqs_queue" "jobs_dlq" {
  name                      = "${var.project}-jobs-dlq"
  message_retention_seconds = 1209600 # 14 days
}

resource "aws_sqs_queue" "jobs" {
  name                       = "${var.project}-jobs"
  visibility_timeout_seconds = 1800 # 6x the Router's 5-minute timeout

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.jobs_dlq.arn
    maxReceiveCount     = 3
  })
}

resource "aws_cloudwatch_log_group" "router" {
  name              = "/aws/lambda/${var.project}-router"
  retention_in_days = 14
}

resource "aws_lambda_function" "router" {
  function_name = "${var.project}-router"
  role          = aws_iam_role.router.arn
  package_type  = "Image"
  image_uri     = "${aws_ecr_repository.router.repository_url}:latest"
  timeout       = 300
  memory_size   = 512

  environment {
    variables = {
      TABLE_NAME      = aws_dynamodb_table.main.name
      ROUTER_MODEL_ID = var.router_model_id
      FAULT_INJECT    = var.fault_inject
    }
  }

  # CI deploys new images; Terraform should not roll them back.
  lifecycle {
    ignore_changes = [image_uri]
  }

  depends_on = [aws_cloudwatch_log_group.router]
}

resource "aws_lambda_event_source_mapping" "router_jobs" {
  event_source_arn        = aws_sqs_queue.jobs.arn
  function_name           = aws_lambda_function.router.arn
  batch_size              = 1
  function_response_types = ["ReportBatchItemFailures"]
}
