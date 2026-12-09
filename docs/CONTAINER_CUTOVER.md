# EC2 container cutover

How to move the live bot on EC2 from the systemd + venv service (`trading-bot.service`) to a container pulled from ECR (`trading-bot-docker.service`). Part A prepares the server and changes nothing about the running bot. Part B is the cutover. Part C is rollback.

Written Nov 29, 2026. Done so far: A0 (volume grown to 16 GiB, Dec 3) and A1 (pull policy attached Nov 29). A2 needed no change. A3–A6 done Dec 5. A7 and Part B done Dec 6: the container has been the live bot since 13:28 ET (18:28 UTC). Part C has not been run.

Files:

| File | What it is |
|---|---|
| `deploy/ec2-ecr-pull-iam-policy.json` | Second policy for the `trading-bot-ec2` instance role: ECR login, plus pull from the `trading-bot` repo only |
| `deploy/trading-bot-docker.service` | systemd unit that runs the image in live mode, with `logs/` mounted |
| `deploy/trading-bot.service` | The existing venv unit, now with `Conflicts=trading-bot-docker.service` |

**Which image:** the runtime code (`src/`, `requirements.txt`, `Dockerfile`) hasn't changed since `ced2e52`, the commit on the server. So any image from `14d1d89` onward runs the same code the server runs now. Use the newest SHA in ECR.

**Only one live copy, ever.** The two units conflict, so starting either one stops the other. A `docker run` started by hand outside systemd is *not* covered by that, so never start the live loop by hand.

Placeholders: `<ACCOUNT_ID>`, `<INSTANCE_ID>`, `<VOLUME_ID>`, `<SNAPSHOT_ID>`, `<server-ip>`, `<SHA>` (full 40-character commit SHA). `REGISTRY` = `<ACCOUNT_ID>.dkr.ecr.us-east-1.amazonaws.com`, shown on the repo's page in the ECR console.

---

## Part A: prepare (safe while the venv bot is running)

None of these steps restart or stop `trading-bot.service`.

### A0. Grow the root volume from 8 to 16 GiB (before installing Docker): done

**Done Dec 3.** The volume is 16 GiB, and `df -h /` on the server shows a 15G filesystem with 9.8G free.

The root disk is 71% used, with 2.0 GB free. Docker plus two images (the live one and the rollback one, C2) would push it past 90%. Growing a gp3 volume is done online, with no reboot and no bot stop. Two limits to know: a volume can't be shrunk again, and it can't be modified a second time for 6 hours. The extra 8 GiB costs about $0.64 a month.

**1. Find the root volume** (laptop, Git Bash):

```
aws ec2 describe-instances --instance-ids <INSTANCE_ID> --region us-east-1 \
    --query 'Reservations[0].Instances[0].BlockDeviceMappings[?DeviceName==`/dev/sda1`].Ebs.VolumeId' --output text
```

That should print one `vol-…`, which is `<VOLUME_ID>`. If it prints nothing, drop the `[?…]` filter and pick the root device's volume.

**2. Snapshot first**, and wait for it to complete:

```
aws ec2 create-snapshot --volume-id <VOLUME_ID> --region us-east-1 \
    --description "trading-bot root before 8->16 GiB resize" \
    --query SnapshotId --output text                     # -> <SNAPSHOT_ID>
aws ec2 wait snapshot-completed --snapshot-ids <SNAPSHOT_ID> --region us-east-1
```

The snapshot is crash-consistent, which is fine for this disk: the bot's state lives in DynamoDB, not on it. It costs a few cents a month; delete it after a clean live week in the container.

**3. Grow the volume:**

```
aws ec2 modify-volume --volume-id <VOLUME_ID> --size 16 --region us-east-1
aws ec2 describe-volumes-modifications --volume-ids <VOLUME_ID> --region us-east-1 \
    --query 'VolumesModifications[0].[ModificationState,Progress]' --output text
```

Repeat the second command until it reads `optimizing` or `completed`. The filesystem can be grown as soon as it reads `optimizing`.

The laptop's default AWS CLI identity is `chris` (admin), so steps 1–3 should work from the laptop as written. If a call is refused anyway (for example, a different profile is active; `aws sts get-caller-identity` shows which one), do steps 2–3 in the console as `chris`:
- **EC2 → Volumes → the volume → Actions → Create snapshot**, and wait for *Completed*.
- Then **Actions → Modify volume → Size 16**.

**4. Grow the partition and filesystem** (on the server):

```
lsblk                     # expect nvme0n1 16G, with nvme0n1p1 (mounted on /) still ~8G
df -hT /                  # expect ext4 (Ubuntu's default); stop here if it isn't
sudo growpart /dev/nvme0n1 1
sudo resize2fs /dev/nvme0n1p1
df -h /                   # expect ~15G size, ~35% used
```

A t3 instance shows its EBS disk as NVMe, so the device is `nvme0n1` and not `xvda`. Check this with `lsblk` before running `growpart`. `growpart` only extends the partition into new free space, and it refuses if there's none. `resize2fs` grows a mounted ext4 filesystem in place.

If something goes wrong here, the bot keeps running on the old 8 GiB size. A broken filesystem would mean restoring from `<SNAPSHOT_ID>`, so don't skip step 2.

### A1. ECR pull permission for the instance role (AWS console, as `chris`): done

**Done Nov 29:** `trading-bot-ec2-ecr-pull` is attached to the `trading-bot-ec2` role.

1. **IAM → Policies → Create policy → JSON:** paste `deploy/ec2-ecr-pull-iam-policy.json`. Name it `trading-bot-ec2-ecr-pull`.
2. **IAM → Roles → `trading-bot-ec2` → Add permissions → Attach policies:** attach `trading-bot-ec2-ecr-pull`.

This is a separate policy, so the existing `trading-bot-ec2` policy (DynamoDB + logs) stays as it is and rollback is a detach. `GetAuthorizationToken` has to be `"*"` because AWS doesn't scope it to a repo. The pull actions are scoped to `trading-bot`. There's no push and no `DescribeImages`.

### A2. IMDSv2 hop limit = 2: already satisfied

**Nothing to change.** On Nov 29, `describe-instances`, run from the laptop (default CLI identity `chris`), showed the instance already has `HttpPutResponseHopLimit = 2`.

Why it matters: a container on Docker's default bridge network is one network hop further from the metadata service than the host. With a hop limit of 1, the IMDSv2 token response is dropped before it reaches the container. boto3 then finds no credentials, and every DynamoDB call fails. Because persistence is best-effort, that would show up only as `DynamoDB |` warnings, while the bot kept trading without state restore. Check 1 in A6 confirms the container really gets the role's credentials.

### A3. Install Docker and the ECR credential helper (on the server): done

**Done Dec 5.**

```
sudo apt-get update
sudo apt-get install -y docker.io amazon-ecr-credential-helper
sudo systemctl enable --now docker
docker --version
```

Both packages come from Ubuntu's own archive, so `unattended-upgrades` keeps them patched. Docker's own apt repo isn't needed: nothing here uses buildx or compose. The `ubuntu` user is deliberately **not** added to the `docker` group, since membership is equivalent to root. Use `sudo docker`.

Memory check: the Docker daemon adds roughly 50–100 MB, on a 1 GB t3.micro with 1 GB swap. Check `free -m` after install. The venv bot and the container never run at the same time, except for the one-off dry run in A6.

### A4. Registry login via the credential helper (on the server): done

**Done Dec 5.**

```
sudo mkdir -p /root/.docker
echo '{"credHelpers": {"<ACCOUNT_ID>.dkr.ecr.us-east-1.amazonaws.com": "ecr-login"}}' \
    | sudo tee /root/.docker/config.json
```

The helper gets an ECR token from the instance role whenever Docker needs one, so there's no `docker login`, no 12-hour token expiry and no AWS CLI on the server. It runs on the host, so it doesn't depend on the hop limit.

### A5. Pull the image and record which one runs (on the server): done

**Done Dec 5:** image `bdc623a`, 558 MB on disk (132 MB compressed), 8.9G free on `/` after the pull.

```
df -h /                                    # need roughly 1.5 GB free
sudo docker pull <REGISTRY>/trading-bot:<SHA>
sudo docker image ls

sudo mkdir -p /etc/trading-bot
echo 'IMAGE=<REGISTRY>/trading-bot:<SHA>' | sudo tee /etc/trading-bot/image.env
```

`/etc/trading-bot/image.env` is the only place the deployed SHA lives. To deploy or roll back, change it and restart.

### A6. Checks inside a container, still alongside the live bot (on the server): done

**Done Dec 5, all three passed:**
1. Credentials: `assumed-role/trading-bot-ec2/<instance-id>`.
2. Dry run: exit 0, all 14 tickers analyzed, 0 would have traded, no `DynamoDB |` warnings. It ran with an added `--memory=300m --memory-swap=300m`, which isn't in the command below, so the bot fit in 300 MB of RAM with no swap.
3. `logs/`: owned by uid 1000 (`ubuntu`), mode 775.

```
IMAGE=<REGISTRY>/trading-bot:<SHA>

# 1. Instance-role credentials reach the container (tests the hop limit).
#    Expect arn:aws:sts::<ACCOUNT_ID>:assumed-role/trading-bot-ec2/i-...
sudo docker run --rm --pull never --entrypoint python "$IMAGE" -c \
    "import boto3; print(boto3.client('sts', region_name='us-east-1').get_caller_identity()['Arn'])"

# 2. Full dry-run cycle: real data, news, Claude and DynamoDB reads; no orders, no writes.
#    The image's default CMD is --dry-run. No logs mount on purpose (see below).
sudo docker run --rm --pull never \
    --env-file /home/ubuntu/ai-trading-platform/.env "$IMAGE"

# 3. The host log dir is writable by the container user (uid 1000).
id -u ubuntu                                           # expect 1000
stat -c '%u %U %a' /home/ubuntu/ai-trading-platform/logs   # expect 1000 ubuntu, owner-writable
```

Pass criteria for the dry run: all 14 tickers analyzed, no tracebacks, and **no `DynamoDB |` warnings** (those mean the container has no credentials, so recheck A2).

The dry run deliberately doesn't mount `logs/`. The live bot is writing `trading.log` at the same time, and two processes using one `RotatingFileHandler` file would interleave lines in CloudWatch and can break rotation. The dry run's output is on the console, which is enough.

The dry run doesn't check DynamoDB *writes*, since dry run skips them. The first live cycle does (Part B).

### A7. Install both units, without enabling the new one (laptop, then server): done

**Done Dec 6**, before the cutover.

From the laptop (Git Bash, repo root), copying only the two unit files:

```
scp -i ~/.ssh/trading-bot.pem deploy/trading-bot.service deploy/trading-bot-docker.service \
    ubuntu@<server-ip>:/tmp/
```

On the server:

```
sudo install -m 644 /tmp/trading-bot.service /tmp/trading-bot-docker.service /etc/systemd/system/
sudo systemctl daemon-reload
systemctl is-active trading-bot          # still: active
systemctl is-enabled trading-bot-docker  # expect: disabled
systemd-analyze verify /etc/systemd/system/trading-bot-docker.service
```

`daemon-reload` doesn't restart the running service. The only change to the venv unit is the added `Conflicts=` line.

**Don't use `push.sh` + `setup_server.sh` for this.** `setup_server.sh` installs and enables `trading-bot.service`. It now has a guard: it exits with an error before changing anything if `trading-bot-docker` is enabled or active. A non-zero exit also stops the restart that follows it in `push.sh`'s suggested `setup_server.sh && sudo systemctl restart trading-bot`. The guard only reaches the server with the next `push.sh`, so A7 copies the units by hand.

The guard can't stop a manual `sudo systemctl start|restart trading-bot`. Because of `Conflicts=`, that command would stop the container and start the venv copy. Only one copy would run, but it might not be the one you meant. Use it only for rollback (C1).

Prep is done when A1–A7 pass and `trading-bot` is still the only thing running.

---

## Part B: cutover (market closed: weekend or after 4pm ET): done

**Done Sun Dec 6, 13:28 ET (18:28 UTC).** One container running. The journal was clean: credentials came from the instance role, and there were no `DynamoDB |` warnings. The `logs/` mount works, and CloudWatch received the lines. The `trading-bot-offline` alarm stayed OK (alarm history read Dec 8: `OK` since Oct 24, no state change since). Memory at idle was 156.5 MiB of the 450 MiB cap. Reboot test passed: `trading-bot` inactive, `trading-bot-docker` active, with a new container ID. Still to check: DynamoDB writes, after Monday's first live cycle. Cycles run at :03 past the hour, so that's about 10:03 AM ET on Dec 7.

```
# Before: note the current state
systemctl is-active trading-bot
tail -n 20 /home/ubuntu/ai-trading-platform/logs/trading.log   # don't stop mid-cycle

# Switch. Starting the docker unit stops the venv unit (Conflicts=),
# but disable the venv unit explicitly so a reboot can't bring it back.
sudo systemctl disable --now trading-bot
sudo systemctl enable --now trading-bot-docker

# Verify
systemctl is-active trading-bot trading-bot-docker   # inactive / active
sudo docker ps                                        # exactly one: trading-bot
journalctl -u trading-bot-docker -n 50
tail -f /home/ubuntu/ai-trading-platform/logs/trading.log
```

Then confirm:

- No `DynamoDB |` warnings; `Market is currently closed` each cycle.
- From the laptop, `aws logs tail /trading-bot/trading.log --since 15m --region us-east-1` shows the container's lines.
- The `trading-bot-offline` alarm stays OK.
- `sudo reboot`, then once it's back: `systemctl is-active trading-bot trading-bot-docker` → `inactive` / `active`, and `docker ps` shows one container.
- On the first market day (Mon Dec 7), after the first cycle (about 10:03 AM ET), check that DynamoDB rows are being written.
  **Done:** the Dec 7 rows in `trading-daily-risk-state` (15:03 UTC) and `trading-monitoring-daily-state` (last update 20:06 UTC) were written by the container.

This replaces the V1 plan's `--restart unless-stopped`: systemd supervises the container, so Docker must not restart it as well.

---

## Part C: rollback

The venv, its code and the `trading-bot.service` unit stay on the server untouched, so rollback is just switching units. No pull, build or copy is needed.

### C1. Back to the venv service (container misbehaves in any way)

```
sudo systemctl disable --now trading-bot-docker
sudo systemctl enable --now trading-bot

systemctl is-active trading-bot trading-bot-docker   # active / inactive
sudo docker ps                                        # empty
tail -f /home/ubuntu/ai-trading-platform/logs/trading.log
```

The log path and CloudWatch shipping are the same either way, so the offline alarm doesn't notice the switch. DynamoDB restores the day's trade count, loss halt and trailing stops when the venv bot starts.

**During market hours:** this is safe, but avoid switching in the middle of a cycle (check the log tail first). A cycle killed between submitting an order and recording it can leave a trade uncounted. The backup stops at Alpaca protect open positions during the few seconds neither copy is running.

### C2. Back to an earlier image (new image is bad, container setup is fine)

```
sudo docker image ls <REGISTRY>/trading-bot         # previous SHA still on disk?
sudo docker pull <REGISTRY>/trading-bot:<OLD_SHA>   # only if it isn't
echo 'IMAGE=<REGISTRY>/trading-bot:<OLD_SHA>' | sudo tee /etc/trading-bot/image.env
sudo systemctl restart trading-bot-docker
```

ECR keeps only the last 10 images (`docs/INFRA_PLAN.md`), but an image already pulled stays on the server until it's removed. So keep the previous image locally after each deploy, and only `docker image rm` the one before that.

### C3. Undo the preparation (only if containers are abandoned)

None of this is needed for C1; leaving it in place is harmless.

- Detach `trading-bot-ec2-ecr-pull` from the `trading-bot-ec2` role.
- Leave the hop limit at 2: it was already 2 before this plan (A2). Leave the 16 GiB volume too, since a volume can't be shrunk.
- `sudo rm /etc/systemd/system/trading-bot-docker.service /etc/trading-bot/image.env && sudo systemctl daemon-reload`
- `sudo apt-get purge -y docker.io amazon-ecr-credential-helper && sudo rm -rf /var/lib/docker /root/.docker`

---

## Follow-ups after cutover

- `setup_server.sh` now refuses to run while `trading-bot-docker` is enabled or active (A7). A container-mode setup script would still be useful.
- Delete the pre-grow snapshot (`<SNAPSHOT_ID>`, A0) after a clean live week in the container.
- `docs/DEPLOY.md` still describes the venv deploy. Update it once the container has had a clean live week.
- Deploying new code becomes: push to `main` → CI pushes `<SHA>` to ECR → on the server, A5's pull + `image.env` edit → `sudo systemctl restart trading-bot-docker`.
