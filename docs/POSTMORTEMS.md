# Postmortems

Short write-ups of failures worth learning from: what broke, why, how it was found, and what changed. Day-to-day issues and test runs are in `docs/ISSUES.md`.

## 2026-11-27: CI couldn't assume the GitHub OIDC role

**What happened.** The first `build-and-push` run on `14d1d89` failed at "Configure AWS credentials (OIDC)" with `Could not assume role with OIDC: Not authorized to perform sts:AssumeRoleWithWebIdentity`. Nothing reached ECR.

**Why.** The role's trust policy required `sub` = `repo:christopher-ms/ai-trading-platform:ref:refs/heads/main`, the name-based format most guides show. This repo has GitHub's immutable subject claims turned on (`use_immutable_subject: true` on `GET /repos/{owner}/{repo}/actions/oidc/customization/sub`). With that setting, GitHub sends the owner and repo IDs as well as their names: `repo:christopher-ms@160685754/ai-trading-platform@1346808699:ref:refs/heads/main`. The condition didn't match, so STS correctly refused. The OIDC provider (audience `sts.amazonaws.com`) was fine.

**Fix.** The trust policy's `sub` now uses the ID-based value, with `StringEquals` and a single value (the console wizard had created `StringLike` with the name listed twice). This is also the safer form: a repo deleted and recreated under the same name gets a new ID, so it can't use the role. The IDs are public, so having them in `scripts/github-oidc-trust-policy.json` exposes nothing new.

**Lesson.** Before writing an OIDC trust policy, read the repo's subject template from the API above instead of assuming the documented default.

## 2026-11-27: the ECR push role needed `ecr:BatchGetImage`

**What happened.** Once the role could be assumed, the re-run built the image but failed at "Push image" with exit code 1. GitHub's public API showed nothing more, and the full job log needs a signed-in user.

**Why.** CloudTrail (`lookup-events` with event source `ecr.amazonaws.com`) showed every layer upload succeeding, then two `BatchGetImage` calls denied: `not authorized to perform: ecr:BatchGetImage on resource: …repository/trading-bot`. `PutImage` was never called. Docker reads the manifest before writing it, so it needs `BatchGetImage`. The push policy had been written from the minimal push action list in AWS's examples, which leaves it out.

**Fix.** `ecr:BatchGetImage` added to `scripts/github-ecr-push-iam-policy.json` and to the console policy, still scoped to the `trading-bot` repo. It allows reading manifests only; downloading layers would also need `ecr:GetDownloadUrlForLayer`, which the role doesn't have. The third attempt on `14d1d89` went green and the full-SHA tag is in ECR.

**Lesson.** When a CI step fails with no useful output, CloudTrail shows the exact API call that was denied, within about 15 minutes.
