# v1.0 Wrap-up Plan

Originally planned for Nov 21–29, 2026. Revised on Nov 26: by then none of the Nov 21–25 items had been started, so the container cutover moved from Thanksgiving to the weekend of Nov 28–29. A weekend works for the same reason a holiday does: the market is closed, so nothing can trade while the bot is between hosts.

Revised again on Dec 5: Part A wasn't finished over Nov 28–29, so the server prep moved to Sat Dec 5, the cutover to Sun Dec 6, and the first live day in the container to Mon Dec 7.

Progress and decisions also go in `docs/PROJECT_LOG.md`; problems and test runs go in `docs/ISSUES.md`.

## Thu Nov 26 (Thanksgiving, market closed)

- [x] Holiday and early-close awareness in the local market-hours fallback, with tests (ISSUES #21). Alpaca's clock already handled holidays; the gap was the fallback used when that clock call fails.
      Done: tests pass for Nov 26 (closed), Nov 27 (1pm close), Dec 24 (1pm close), Dec 25 and Jan 1 2027 (closed).
- [x] Does a PENDING (queued) BUY count toward the trade cap, the position cap and the "already held" rule? It counted toward the trade cap (ISSUES #5) but not the other two. Fixed (ISSUES #22).
- [x] Proof that exits still run when Finnhub/Anthropic are down: `src/main.py::run()` calls `check_open_positions()` before `monitoring.run_health_checks()`, and `tests/test_main.py` checks that order.
- [x] Commit and push. Done Nov 27: `ced2e52`, with `da66078` pushed too.

## Fri Nov 27 (market closes at 1pm)

- [x] No changes before 1pm. After the close, deploy with `push.sh`. Check the server's tests pass, `STOCKS` is right, and the logs are clean.
      Done Nov 27: service restarted 18:57 UTC and restored the day's state from DynamoDB. At 1:57pm ET the local pre-filter itself reported the market closed, which only the new holiday table does.
- [x] AWS console, as `chris`: GitHub OIDC provider, plus a role trusted only by this repo's `main` branch (`aud` = `sts.amazonaws.com`) and allowed to push only to the `trading-bot` ECR repo. Store the role ARN on GitHub, not in the code (public repo).
      Done Nov 27: role `github-actions-ecr-push`, ARN in the `AWS_ROLE_ARN` repo secret. The `sub` had to use GitHub's ID-based format (`docs/POSTMORTEMS.md`).
      Policies to paste: `scripts/github-oidc-trust-policy.json` (replace `<ACCOUNT_ID>`) and `scripts/github-ecr-push-iam-policy.json`.
- [x] GitHub Actions workflow runs the unit tests (90 now) on every push and PR. The test job needs no AWS access.
      Done Nov 27: `.github/workflows/tests.yml`, first run on `f1f36af` green.

## Sat Nov 28

- [x] The workflow builds the image and pushes it to ECR, tagged with the commit SHA (never `latest`; see `docs/INFRA_PLAN.md`). Only on `main`, and only after the tests pass.
      Done early, Nov 27: `14d1d89`'s full-SHA tag is in ECR (third attempt; the push role also needed `ecr:BatchGetImage`, `docs/POSTMORTEMS.md`). Actions bumped to Node 24 versions.
- [x] Write the rollback commands down: stop the container, then `systemctl enable --now trading-bot`.
      Done Nov 29: `docs/CONTAINER_CUTOVER.md` Part C. The container runs under its own systemd unit, `trading-bot-docker.service`, which conflicts with `trading-bot.service`, instead of under `--restart unless-stopped`.

## Sat Dec 5 (Part A)

- [x] Prepare EC2 (no cutover yet). Written up step by step in `docs/CONTAINER_CUTOVER.md` Part A (Nov 29):
  - [x] Grow the root volume to 16 GiB (A0). Done Dec 3: filesystem now 15G, 9.8G free.
  - [x] Give the instance role ECR pull permission (A1). Done Nov 29: `trading-bot-ec2-ecr-pull` attached.
  - [x] Install Docker, set up the ECR credential helper and pull the image (A3–A5). Done Dec 5.
  - [x] Mount the host's `logs/` into the container so the CloudWatch agent still ships it. The container runs as uid 1000 (`bot`), so the host directory must be writable by uid 1000.
        Done Dec 5: the writability check is A6 check 3. The mount itself is in `trading-bot-docker.service`, so it takes effect at cutover.
  - [x] Install both units without enabling the new one (A7). Done Dec 6, just before the cutover.

## Sun Dec 6 (cutover)

- [x] Run the container on EC2 in `--dry-run` while systemd is still live. This checks reading from DynamoDB and the instance-role credentials. It doesn't check writes, because dry run skips them.
      Done early, Dec 5, as `docs/CONTAINER_CUTOVER.md` A6.
- [x] Run `systemctl stop` and `systemctl disable` on the trading-bot service. Disable it but don't delete it, so you can roll back.
- [x] Start the container in live mode with an explicit override of the `--dry-run` default, `--env-file`, and `--restart unless-stopped`.
      Done Dec 6, 18:28 UTC, under `trading-bot-docker.service` instead of `--restart unless-stopped` (systemd supervises the container, `docs/CONTAINER_CUTOVER.md` Part B).
- [x] Verify:
  - DynamoDB state was restored. **Not separately confirmed.** Container writes are confirmed (Dec 7 and Dec 8 rows in both state tables), but the restore log line has not been observed in the container yet.
  - CloudWatch logs are flowing.
  - The offline alarm is still OK.
      Done Dec 6, except the restore above. Alarm confirmed by reading its history on Dec 8: `OK` since Oct 24, no state change since.
- [x] Reboot the instance and confirm only one copy comes back: the container, not systemd.
      Done Dec 6: `trading-bot` inactive, `trading-bot-docker` active, one container.

## Mon Dec 7 (first live day in the container)

- [x] Watch the first live cycles with `aws logs tail`. Make no changes during market hours.
      Done, reviewed after the fact on Dec 8 from CloudWatch: first cycle 10:03 AM ET, hourly after that, no errors and no `DynamoDB |` warnings. AAPL and COST checked every cycle (`position OK`), no orders.
- [x] After the first live cycle, confirm DynamoDB rows are being written.
      Done (checked Dec 8): `trading-daily-risk-state` and `trading-monitoring-daily-state` both have Dec 7 rows written by the container (15:03 and 20:06 UTC), and Dec 8 rows too.

## Week of Dec 7 (light)

- [ ] README, architecture diagram, and screenshots (no account ID).
- [ ] Resume and LinkedIn bullets (SAA, this project, Lockheed bullets with real numbers), plus 20 minutes of unaided Python.
- [ ] Stretch: Terraform imports (DynamoDB, log group, EC2 role) OR local Kubernetes.
- [ ] Final commit, tag v1.0, and a 1-hour recall session.

## Recall (no notes)

- What does OIDC replace, and why is that safer than stored AWS keys?
- Why immutable tags, and what does that force the workflow to do?
- Why cut over while the market is closed?
- Why must only one live copy ever run? How could a reboot break that?
- What happens when the container restarts mid-day? (DynamoDB restore)
