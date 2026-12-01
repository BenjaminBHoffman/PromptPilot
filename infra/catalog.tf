# Model catalog (Plan: Step 1.1)
#
# catalog.json is the single source of truth for the models. It is used to:
#   - seed the CATALOG items in DynamoDB (aws_dynamodb_table_item, added with data.tf)
#   - build the Router's bedrock:InvokeModel resource list in iam.tf

locals {
  catalog = jsondecode(file("${path.module}/catalog.json"))

  bedrock_model_arns = distinct(concat(
    [for m in local.catalog : "arn:aws:bedrock:${var.region}::foundation-model/${m.bedrockModelId}"],
    ["arn:aws:bedrock:${var.region}::foundation-model/${var.router_model_id}"],
  ))
}
