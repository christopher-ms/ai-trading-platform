# Infrastructure Plan

## ECR image tags

The `trading-bot` ECR repository has immutable tags (`terraform/ecr.tf`), so a pushed tag can't be overwritten.

- **CI/CD must tag every image with its commit SHA and never reuse a tag.** Pushing a tag that already exists fails.
- Don't use moving tags such as `latest`. The first push would work and every later one would fail.
- The lifecycle rule keeps only the last 10 images, so an older commit's image has to be rebuilt to roll back to it.
