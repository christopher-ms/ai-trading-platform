terraform {
  # 1.11 is the first release where the S3 backend's native locking
  # (use_lockfile) is generally available.
  required_version = ">= 1.11"

  # Settings are in backend.hcl (gitignored), because the bucket name stays
  # out of this public repo: terraform init -backend-config=backend.hcl
  backend "s3" {}

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.aws_region
}
