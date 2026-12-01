# Monitoring (Owner: Logan. Plan: Step 4.3) - Phase 4, not needed for Phase 1.
#
# - SNS topic with an email subscription per address in var.alert_emails
# - Alarms: DLQ >= 1, Router errors > 3 in 5 min, oldest message > 5 min,
#   API 5xx > 5%, FallbackUsed > 30% in 1 hour
# - One CloudWatch dashboard
