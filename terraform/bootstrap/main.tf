# The bucket that holds Terraform's remote state. It lives in its own root
# with LOCAL state because it has to exist before anything can be stored in
# it. Its terraform.tfstate stays on this machine (gitignored).

# Bucket names are global across all of AWS, so this needs a unique suffix.
# Random rather than the account ID, which must stay out of the public repo.
resource "random_id" "state_bucket_suffix" {
  byte_length = 4
}

resource "aws_s3_bucket" "state" {
  bucket = "trading-bot-tfstate-${random_id.state_bucket_suffix.hex}"

  # Deleting this bucket would orphan every resource tracked in it.
  lifecycle {
    prevent_destroy = true
  }
}

# Keeps every past copy of the state, so a bad write can be rolled back.
resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id

  versioning_configuration {
    status = "Enabled"
  }
}

# State holds resource IDs, the account ID and the alert email address.
resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "state" {
  bucket = aws_s3_bucket.state.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}
