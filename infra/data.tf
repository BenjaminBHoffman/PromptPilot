# Data (Owner: Ben. Plan: Step 1.1)

resource "aws_dynamodb_table" "main" {
  name         = var.project
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "PK"
  range_key    = "SK"

  attribute {
    name = "PK"
    type = "S"
  }

  attribute {
    name = "SK"
    type = "S"
  }
}

# One item per model in catalog.json (see catalog.tf).
resource "aws_dynamodb_table_item" "model" {
  for_each = { for m in local.catalog : m.SK => m }

  table_name = aws_dynamodb_table.main.name
  hash_key   = aws_dynamodb_table.main.hash_key
  range_key  = aws_dynamodb_table.main.range_key

  item = jsonencode({
    PK             = { S = "CATALOG" }
    SK             = { S = each.value.SK }
    displayName    = { S = each.value.displayName }
    bedrockModelId = { S = each.value.bedrockModelId }
    parameters     = { S = each.value.parameters }
    contextWindow  = { N = tostring(each.value.contextWindow) }
    priceInPer1M   = { N = tostring(each.value.priceInPer1M) }
    priceOutPer1M  = { N = tostring(each.value.priceOutPer1M) }
    speedTier      = { S = each.value.speedTier }
    strengths      = { L = [for s in each.value.strengths : { S = s }] }
  })
}
