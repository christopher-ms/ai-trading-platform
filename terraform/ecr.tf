# Holds the bot's Docker images. The name must stay "trading-bot": that's the
# only repository scripts/terraform-state-ecr-iam-policy.json allows.
resource "aws_ecr_repository" "bot" {
  name = "trading-bot"

  # A tag can't be overwritten once pushed, so CI/CD must tag each image with
  # its commit SHA and never reuse a tag (docs/INFRA_PLAN.md).
  image_tag_mutability = "IMMUTABLE"

  encryption_configuration {
    encryption_type = "AES256"
  }

  # Basic scanning only. Enhanced scanning is a paid Amazon Inspector feature.
  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_lifecycle_policy" "bot" {
  repository = aws_ecr_repository.bot.name

  policy = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Keep the last 10 images"
        selection = {
          tagStatus   = "any"
          countType   = "imageCountMoreThan"
          countNumber = 10
        }
        action = {
          type = "expire"
        }
      }
    ]
  })
}
