# HTTP API (Owner: Ben. Plan: Steps 1.4 and 1.5)

resource "aws_apigatewayv2_api" "http" {
  name          = var.project
  protocol_type = "HTTP"

  cors_configuration {
    allow_origins = ["https://${aws_cloudfront_distribution.site.domain_name}", "http://localhost:5173"]
    allow_methods = ["GET", "POST", "OPTIONS"]
    allow_headers = ["authorization", "content-type"]
    max_age       = 3600
  }
}

resource "aws_apigatewayv2_authorizer" "cognito" {
  api_id           = aws_apigatewayv2_api.http.id
  name             = "cognito"
  authorizer_type  = "JWT"
  identity_sources = ["$request.header.Authorization"]

  jwt_configuration {
    audience = [aws_cognito_user_pool_client.web.id]
    issuer   = "https://cognito-idp.${var.region}.amazonaws.com/${aws_cognito_user_pool.main.id}"
  }
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.http.id
  name        = "$default"
  auto_deploy = true

  default_route_settings {
    throttling_rate_limit  = 5
    throttling_burst_limit = 10
  }
}

# ---------- Writes: API Gateway -> SQS (no Lambda) ----------
# VERIFY FIRST: after deploying, send one POST and confirm the Router log shows
# the real Cognito sub in the userSub attribute (see PHASE1-GUIDE.md).

resource "aws_apigatewayv2_integration" "submit_prompt" {
  api_id                 = aws_apigatewayv2_api.http.id
  integration_type       = "AWS_PROXY"
  integration_subtype    = "SQS-SendMessage"
  credentials_arn        = aws_iam_role.apigw_sqs.arn
  payload_format_version = "1.0"

  request_parameters = {
    QueueUrl    = aws_sqs_queue.jobs.url
    MessageBody = "$request.body"
    MessageAttributes = jsonencode({
      type    = { DataType = "String", StringValue = "ROUTE" }
      userSub = { DataType = "String", StringValue = "$${context.authorizer.claims.sub}" }
    })
  }
}

resource "aws_apigatewayv2_route" "submit_prompt" {
  api_id             = aws_apigatewayv2_api.http.id
  route_key          = "POST /prompts"
  target             = "integrations/${aws_apigatewayv2_integration.submit_prompt.id}"
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.cognito.id
}

resource "aws_apigatewayv2_integration" "submit_run" {
  api_id                 = aws_apigatewayv2_api.http.id
  integration_type       = "AWS_PROXY"
  integration_subtype    = "SQS-SendMessage"
  credentials_arn        = aws_iam_role.apigw_sqs.arn
  payload_format_version = "1.0"

  request_parameters = {
    QueueUrl    = aws_sqs_queue.jobs.url
    MessageBody = "$request.body"
    MessageAttributes = jsonencode({
      type     = { DataType = "String", StringValue = "RUN" }
      userSub  = { DataType = "String", StringValue = "$${context.authorizer.claims.sub}" }
      promptId = { DataType = "String", StringValue = "$${request.path.id}" }
    })
  }
}

resource "aws_apigatewayv2_route" "submit_run" {
  api_id             = aws_apigatewayv2_api.http.id
  route_key          = "POST /prompts/{id}/runs"
  target             = "integrations/${aws_apigatewayv2_integration.submit_run.id}"
  authorization_type = "JWT"
  authorizer_id      = aws_apigatewayv2_authorizer.cognito.id
}

# ---------- Reads: API Gateway -> read Lambda ----------

data "archive_file" "read_api" {
  type        = "zip"
  source_dir  = "${path.module}/../read_api"
  output_path = "${path.module}/build/read_api.zip"
  excludes    = ["__pycache__", "tests", ".pytest_cache", "requirements-dev.txt"]
}

resource "aws_cloudwatch_log_group" "read_api" {
  name              = "/aws/lambda/${var.project}-read-api"
  retention_in_days = 14
}

resource "aws_lambda_function" "read_api" {
  function_name    = "${var.project}-read-api"
  role             = aws_iam_role.read_api.arn
  runtime          = "python3.12"
  handler          = "handler.lambda_handler"
  filename         = data.archive_file.read_api.output_path
  source_code_hash = data.archive_file.read_api.output_base64sha256
  timeout          = 10
  memory_size      = 256

  environment {
    variables = {
      TABLE_NAME = aws_dynamodb_table.main.name
    }
  }

  depends_on = [aws_cloudwatch_log_group.read_api]
}

resource "aws_lambda_permission" "read_api" {
  statement_id  = "AllowApiGateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.read_api.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.http.execution_arn}/*/*"
}

resource "aws_apigatewayv2_integration" "read_api" {
  api_id                 = aws_apigatewayv2_api.http.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.read_api.invoke_arn
  payload_format_version = "2.0"
}

locals {
  read_routes = {
    list_prompts = { key = "GET /prompts", auth = true }
    get_prompt   = { key = "GET /prompts/{id}", auth = true }
    list_models  = { key = "GET /models", auth = true }
    health       = { key = "GET /health", auth = false }
  }
}

resource "aws_apigatewayv2_route" "read" {
  for_each = local.read_routes

  api_id             = aws_apigatewayv2_api.http.id
  route_key          = each.value.key
  target             = "integrations/${aws_apigatewayv2_integration.read_api.id}"
  authorization_type = each.value.auth ? "JWT" : "NONE"
  authorizer_id      = each.value.auth ? aws_apigatewayv2_authorizer.cognito.id : null
}
