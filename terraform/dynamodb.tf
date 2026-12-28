# The bot's four DynamoDB tables (src/data/db.py), created by hand with
# scripts/setup_dynamodb.py and imported in imports.tf. Names must match the
# defaults in src/config.py and the table ARNs in
# scripts/dynamodb-iam-policy.json.
#
# Settings mirror the live tables exactly: on-demand billing, no TTL, no
# point-in-time recovery, no deletion protection, no tags. Changing any of
# them here is a real change to the live tables on the next apply.
#
# attribute_definitions only lists key attributes (DynamoDB rejects any
# other), which for trading-trade-history includes trading_date because it
# is the hash key of its by-date-index GSI.
#
# prevent_destroy on every table: each holds live trading state (daily loss
# halt, trailing stops) or the only audit log of trades.

resource "aws_dynamodb_table" "daily_risk_state" {
  name         = "trading-daily-risk-state"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "trading_date"

  attribute {
    name = "trading_date"
    type = "S"
  }

  ttl {
    enabled        = false
    attribute_name = ""
  }

  point_in_time_recovery {
    enabled = false
  }

  deletion_protection_enabled = false

  tags = {}

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_dynamodb_table" "trailing_stops" {
  name         = "trading-trailing-stops"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "symbol"

  attribute {
    name = "symbol"
    type = "S"
  }

  ttl {
    enabled        = false
    attribute_name = ""
  }

  point_in_time_recovery {
    enabled = false
  }

  deletion_protection_enabled = false

  tags = {}

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_dynamodb_table" "monitoring_daily_state" {
  name         = "trading-monitoring-daily-state"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "tracking_date"

  attribute {
    name = "tracking_date"
    type = "S"
  }

  ttl {
    enabled        = false
    attribute_name = ""
  }

  point_in_time_recovery {
    enabled = false
  }

  deletion_protection_enabled = false

  tags = {}

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_dynamodb_table" "trade_history" {
  name         = "trading-trade-history"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "symbol"
  range_key    = "executed_at"

  attribute {
    name = "symbol"
    type = "S"
  }

  attribute {
    name = "executed_at"
    type = "S"
  }

  attribute {
    name = "trading_date"
    type = "S"
  }

  # Lets a whole day's trades be queried without a scan.
  global_secondary_index {
    name            = "by-date-index"
    hash_key        = "trading_date"
    range_key       = "executed_at"
    projection_type = "ALL"
  }

  ttl {
    enabled        = false
    attribute_name = ""
  }

  point_in_time_recovery {
    enabled = false
  }

  deletion_protection_enabled = false

  tags = {}

  lifecycle {
    prevent_destroy = true
  }
}
