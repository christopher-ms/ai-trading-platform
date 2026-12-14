# The EC2 instance's role and instance profile, created by hand per
# docs/DEPLOY.md and imported in imports.tf. The two policies it attaches are
# still hand-managed customer-managed policies (deploy/ec2-role-policy.json
# and the ECR pull policy); only the attachments are managed here.

locals {
  policy_arn_prefix = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:policy"
}

resource "aws_iam_role" "ec2" {
  name        = "trading-bot-ec2"
  description = "Allows EC2 instances to call AWS services on your behalf."

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })

  # The running instance depends on this role for DynamoDB, logs and ECR.
  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_iam_instance_profile" "ec2" {
  name = aws_iam_role.ec2.name
  role = aws_iam_role.ec2.name
}

# DynamoDB tables + writing to the /trading-bot/* log groups.
resource "aws_iam_role_policy_attachment" "ec2_app" {
  role       = aws_iam_role.ec2.name
  policy_arn = "${local.policy_arn_prefix}/trading-bot-ec2"
}

# Pulling the bot image from the trading-bot ECR repository.
resource "aws_iam_role_policy_attachment" "ec2_ecr_pull" {
  role       = aws_iam_role.ec2.name
  policy_arn = "${local.policy_arn_prefix}/trading-bot-ec2-ecr-pull"
}
