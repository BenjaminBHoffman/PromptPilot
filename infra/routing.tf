# Async routing (Owner: Ben for queues, Charlie for the Router. Plan: Steps 1.3 and 1.6)
#
# - SQS job queue: visibility timeout 30 minutes (6x the Router timeout)
# - DLQ with redrive policy, maxReceiveCount = 3
# - Router Lambda from the ECR image, 5-minute timeout,
#   lifecycle { ignore_changes = [image_uri] } so CI deploys do not fight Terraform
# - Event source mapping: batch size 1, ReportBatchItemFailures
