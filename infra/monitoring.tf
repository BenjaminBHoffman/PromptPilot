# Monitoring (Owner: Logan. Plan: Step 4.3)
#
# - SNS topic with an email subscription per address in var.alert_emails
# - Alarms: DLQ >= 1, Router errors > 3 in 5 min, oldest message > 5 min,
#   API 5xx > 5%, FallbackUsed > 30% in 1 hour
# - One CloudWatch dashboard and a saved Logs Insights query
#
# AgentSteps, FallbackUsed, and JobFailures are custom metrics the Router
# prints in Embedded Metric Format (router/app/metrics.py). They need no IAM.

locals {
  alarm_actions = [aws_sns_topic.alerts.arn]

  # Where the Router's custom metrics live (must match router/app/metrics.py).
  custom_namespace  = "PromptPilot"
  custom_dimensions = { Service = "router" }
}

# ---------- Alerts ----------

resource "aws_sns_topic" "alerts" {
  name = "${var.project}-alerts"

  # alert_emails comes from the git-ignored terraform.tfvars. Without that file
  # the list is empty and an apply would delete everyone's subscriptions.
  lifecycle {
    precondition {
      condition     = length(var.alert_emails) > 0
      error_message = "alert_emails is empty. Copy infra/terraform.tfvars.example to infra/terraform.tfvars and list the team's email addresses."
    }
  }
}

# AWS emails each address a confirmation link; nothing arrives until it's clicked.
resource "aws_sns_topic_subscription" "email" {
  for_each = toset(var.alert_emails)

  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = each.value
}

# ---------- Alarms ----------

resource "aws_cloudwatch_metric_alarm" "dlq_not_empty" {
  alarm_name          = "${var.project}-dlq-not-empty"
  alarm_description   = "A job failed 3 times and is in the dead-letter queue. See docs/PHASE4-5-GUIDE.md to inspect it, then redrive or purge."
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateNumberOfMessagesVisible"
  dimensions          = { QueueName = aws_sqs_queue.jobs_dlq.name }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = 1
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
}

# The handler catches exceptions and reports them as batch item failures, so
# Lambda's own Errors metric only sees crashes and timeouts. JobFailures counts
# the caught ones; the alarm adds the two.
resource "aws_cloudwatch_metric_alarm" "router_errors" {
  alarm_name          = "${var.project}-router-errors"
  alarm_description   = "More than 3 failed Router attempts in 5 minutes (caught exceptions plus crashes and timeouts)."
  comparison_operator = "GreaterThanThreshold"
  threshold           = 3
  evaluation_periods  = 1
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions

  metric_query {
    id          = "failures"
    expression  = "FILL(caught, 0) + FILL(crashed, 0)"
    label       = "Failed Router attempts"
    return_data = true
  }

  metric_query {
    id = "caught"

    metric {
      namespace   = local.custom_namespace
      metric_name = "JobFailures"
      dimensions  = local.custom_dimensions
      stat        = "Sum"
      period      = 300
    }
  }

  metric_query {
    id = "crashed"

    metric {
      namespace   = "AWS/Lambda"
      metric_name = "Errors"
      dimensions  = { FunctionName = aws_lambda_function.router.function_name }
      stat        = "Sum"
      period      = 300
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "queue_age" {
  alarm_name          = "${var.project}-queue-oldest-message"
  alarm_description   = "A job has waited more than 5 minutes in the queue: the Router is down, paused, or failing."
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateAgeOfOldestMessage"
  dimensions          = { QueueName = aws_sqs_queue.jobs.name }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = 300
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "api_5xx_rate" {
  alarm_name          = "${var.project}-api-5xx-rate"
  alarm_description   = "More than 5% of API requests returned a 5xx error in 5 minutes."
  comparison_operator = "GreaterThanThreshold"
  threshold           = 5
  evaluation_periods  = 1
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions

  metric_query {
    id          = "rate"
    expression  = "IF(requests > 0, 100 * FILL(errors, 0) / requests, 0)"
    label       = "5xx rate (%)"
    return_data = true
  }

  metric_query {
    id = "errors"

    metric {
      namespace   = "AWS/ApiGateway"
      metric_name = "5xx"
      dimensions  = { ApiId = aws_apigatewayv2_api.http.id }
      stat        = "Sum"
      period      = 300
    }
  }

  metric_query {
    id = "requests"

    metric {
      namespace   = "AWS/ApiGateway"
      metric_name = "Count"
      dimensions  = { ApiId = aws_apigatewayv2_api.http.id }
      stat        = "Sum"
      period      = 300
    }
  }
}

# FallbackUsed is 1 or 0 per recommendation, so its Average is the fallback rate.
resource "aws_cloudwatch_metric_alarm" "fallback_rate" {
  alarm_name          = "${var.project}-fallback-rate"
  alarm_description   = "The rule-based fallback made more than 30% of the last hour's recommendations: the agent model is misbehaving."
  namespace           = local.custom_namespace
  metric_name         = "FallbackUsed"
  dimensions          = local.custom_dimensions
  statistic           = "Average"
  period              = 3600
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0.3
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
}

# ---------- Saved Logs Insights query (debugging and the demo) ----------

resource "aws_cloudwatch_query_definition" "prompt_timeline" {
  name            = "${var.project}/prompt-timeline"
  log_group_names = [aws_cloudwatch_log_group.router.name]

  query_string = <<-EOT
    fields @timestamp, event, attempt, step, tool, ms, ok, modelId, usedFallback, error
    | filter promptId = "PASTE-A-PROMPT-ID-HERE"
    | sort @timestamp asc
  EOT
}

# ---------- Dashboard ----------

resource "aws_cloudwatch_dashboard" "main" {
  dashboard_name = var.project

  dashboard_body = jsonencode({
    widgets = [
      {
        type   = "alarm"
        x      = 0
        y      = 0
        width  = 24
        height = 3
        properties = {
          title = "Alarms"
          alarms = [
            aws_cloudwatch_metric_alarm.dlq_not_empty.arn,
            aws_cloudwatch_metric_alarm.router_errors.arn,
            aws_cloudwatch_metric_alarm.queue_age.arn,
            aws_cloudwatch_metric_alarm.api_5xx_rate.arn,
            aws_cloudwatch_metric_alarm.fallback_rate.arn,
          ]
        }
      },
      {
        type   = "metric"
        x      = 0
        y      = 3
        width  = 8
        height = 6
        properties = {
          title  = "API requests (per 5 min)"
          region = var.region
          stat   = "Sum"
          period = 300
          metrics = [
            ["AWS/ApiGateway", "Count", "ApiId", aws_apigatewayv2_api.http.id, { label = "Requests" }],
            [".", "4xx", ".", ".", { label = "4xx" }],
            [".", "5xx", ".", ".", { label = "5xx" }],
          ]
        }
      },
      {
        type   = "metric"
        x      = 8
        y      = 3
        width  = 8
        height = 6
        properties = {
          title  = "Agent steps per recommendation"
          region = var.region
          period = 300
          metrics = [
            [local.custom_namespace, "AgentSteps", "Service", "router", { stat = "Average", label = "Average" }],
            ["...", { stat = "Maximum", label = "Maximum" }],
          ]
        }
      },
      {
        type   = "metric"
        x      = 16
        y      = 3
        width  = 8
        height = 6
        properties = {
          title  = "Fallback rate (% of recommendations)"
          region = var.region
          period = 300
          metrics = [
            [{ expression = "100 * fallback", label = "Fallback %", id = "pct" }],
            [local.custom_namespace, "FallbackUsed", "Service", "router", { stat = "Average", id = "fallback", visible = false }],
          ]
          annotations = { horizontal = [{ value = 30, label = "Alarm above 30% over an hour" }] }
        }
      },
      {
        type   = "metric"
        x      = 0
        y      = 9
        width  = 8
        height = 6
        properties = {
          title  = "Job queue depth"
          region = var.region
          stat   = "Maximum"
          period = 60
          metrics = [
            ["AWS/SQS", "ApproximateNumberOfMessagesVisible", "QueueName", aws_sqs_queue.jobs.name, { label = "Waiting" }],
            [".", "ApproximateNumberOfMessagesNotVisible", ".", ".", { label = "In progress or waiting to retry" }],
          ]
        }
      },
      {
        type   = "metric"
        x      = 8
        y      = 9
        width  = 8
        height = 6
        properties = {
          title  = "Oldest job in the queue (seconds)"
          region = var.region
          stat   = "Maximum"
          period = 60
          metrics = [
            ["AWS/SQS", "ApproximateAgeOfOldestMessage", "QueueName", aws_sqs_queue.jobs.name, { label = "Age" }],
          ]
          annotations = { horizontal = [{ value = 300, label = "Alarm above 5 minutes" }] }
        }
      },
      {
        type   = "metric"
        x      = 16
        y      = 9
        width  = 8
        height = 6
        properties = {
          title  = "Dead-letter queue depth"
          region = var.region
          stat   = "Maximum"
          period = 60
          metrics = [
            ["AWS/SQS", "ApproximateNumberOfMessagesVisible", "QueueName", aws_sqs_queue.jobs_dlq.name, { label = "Jobs in the DLQ" }],
          ]
        }
      },
      {
        type   = "metric"
        x      = 0
        y      = 15
        width  = 12
        height = 6
        properties = {
          title  = "Router failures (per 5 min)"
          region = var.region
          stat   = "Sum"
          period = 300
          metrics = [
            [local.custom_namespace, "JobFailures", "Service", "router", { label = "Failed attempts (caught)" }],
            ["AWS/Lambda", "Errors", "FunctionName", aws_lambda_function.router.function_name, { label = "Crashes and timeouts" }],
            [".", "Throttles", ".", ".", { label = "Throttles" }],
          ]
        }
      },
      {
        type   = "metric"
        x      = 12
        y      = 15
        width  = 12
        height = 6
        properties = {
          title  = "Router duration (ms)"
          region = var.region
          period = 300
          metrics = [
            ["AWS/Lambda", "Duration", "FunctionName", aws_lambda_function.router.function_name, { stat = "Average", label = "Average" }],
            ["...", { stat = "Maximum", label = "Maximum" }],
          ]
        }
      },
      {
        type   = "log"
        x      = 0
        y      = 21
        width  = 24
        height = 7
        properties = {
          title  = "Recent Router events (prompt text is never logged)"
          region = var.region
          view   = "table"
          query  = "SOURCE '${aws_cloudwatch_log_group.router.name}' | fields @timestamp, event, type, promptId, runId, attempt, step, tool, ms, ok, error | filter ispresent(event) | sort @timestamp desc | limit 50"
        }
      },
    ]
  })
}

# ---------- Outputs (used by docs/PHASE4-5-GUIDE.md) ----------

output "dashboard_url" {
  value = "https://${var.region}.console.aws.amazon.com/cloudwatch/home?region=${var.region}#dashboards:name=${aws_cloudwatch_dashboard.main.dashboard_name}"
}

output "alerts_topic_arn" {
  value = aws_sns_topic.alerts.arn
}

output "dlq_url" {
  value = aws_sqs_queue.jobs_dlq.url
}

output "router_event_source_mapping_uuid" {
  description = "Pause or resume the Router's queue polling (the queue-age alarm test)."
  value       = aws_lambda_event_source_mapping.router_jobs.uuid
}
