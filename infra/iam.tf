# IAM (Owner: Ben; reviewed by everyone. Plan: Steps 1.4, 1.5, 1.6, 3.1)
#
# - API Gateway role: sqs:SendMessage on the job queue only
# - Read Lambda role: dynamodb:GetItem, dynamodb:Query on the table
# - Router role: SQS receive/delete/change-visibility/get-attributes on the job queue;
#   DynamoDB GetItem, PutItem, UpdateItem, Query; bedrock:InvokeModel on local.bedrock_model_arns
# - Each Lambda writes only to its own log group
