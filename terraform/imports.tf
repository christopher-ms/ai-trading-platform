# Import blocks for resources that were created by hand (docs/DEPLOY.md) and
# are now managed here. Once applied, these blocks are no-ops and can be
# deleted, but keeping them is harmless.

data "aws_caller_identity" "current" {}

import {
  to = aws_cloudwatch_log_group.trading
  id = var.log_group_name
}

import {
  to = aws_iam_role.ec2
  id = "trading-bot-ec2"
}

import {
  to = aws_iam_instance_profile.ec2
  id = "trading-bot-ec2"
}

import {
  to = aws_iam_role_policy_attachment.ec2_app
  id = "trading-bot-ec2/arn:aws:iam::${data.aws_caller_identity.current.account_id}:policy/trading-bot-ec2"
}

import {
  to = aws_iam_role_policy_attachment.ec2_ecr_pull
  id = "trading-bot-ec2/arn:aws:iam::${data.aws_caller_identity.current.account_id}:policy/trading-bot-ec2-ecr-pull"
}
