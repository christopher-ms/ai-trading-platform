# Local Kubernetes (kind)

Runs the bot in a local [kind](https://kind.sigs.k8s.io/) cluster, for learning. The real bot runs on EC2 (`docs/CONTAINER_CUTOVER.md`).

## Warning: only one live bot, ever

`live/deployment.yaml` is the live loop. The EC2 bot trades the same Alpaca paper account, and two live copies double-trade. `replicas: 1` only limits copies inside this cluster; Kubernetes knows nothing about EC2.

- **Don't apply `live/deployment.yaml` with real keys while the server bot is running.**
- **Never run `kubectl apply -R -f k8s/`.** `-R` (recursive) goes into `live/` and starts the live loop. Without `-R`, kubectl skips subfolders, which is why the file is in one. Still, apply files by name, as below.

The dry-run Job places no orders and is safe to run at any time.

| File | What it is |
|---|---|
| `namespace.yaml` | The `trading-bot` namespace that holds everything else |
| `job-dryrun.yaml` | One `--dry-run` cycle, then exit |
| `live/deployment.yaml` | The live loop. See the warning above |

## Run the dry run

Run these from the repo root. They work in PowerShell and Git Bash, and assume a kind cluster named `trading` (`kind create cluster --name trading` makes one).

1. Check that kubectl points at the local cluster. This should print `kind-trading`:

   ```
   kubectl config current-context
   ```

2. Build the image and copy it into the cluster. kind's node can't see your Docker images until you load them:

   ```
   docker build -t trading-bot:local .
   kind load docker-image trading-bot:local --name trading
   ```

3. Create the namespace:

   ```
   kubectl apply -f k8s/namespace.yaml
   ```

4. Create the Secret from `.env`:

   ```
   kubectl create secret generic bot-env --from-env-file=.env -n trading-bot
   ```

   Never commit a Secret, and don't save this one as YAML: its values are only base64-encoded, which anyone can decode. Don't add AWS keys to `.env` either, since every line in it goes into the Secret.

5. Run the Job and follow its logs:

   ```
   kubectl apply -f k8s/job-dryrun.yaml
   kubectl logs -n trading-bot job/trading-bot-dryrun -f
   ```

   If the logs command says the container is still being created, wait a few seconds and repeat it.

**Success is the log line `DRY RUN complete: ...`**, not the Job's `Complete` status. If Alpaca, Finnhub or Anthropic is unreachable, the bot logs an error and still exits 0, so the Job shows `Complete` anyway.

If there are no logs at all, look at the events at the bottom of:

```
kubectl describe pod -n trading-bot -l app=trading-bot-dryrun
```

- `ErrImageNeverPull`: the image isn't in the cluster. Repeat step 2.
- `CreateContainerConfigError`: the `bot-env` Secret is missing. Repeat step 4.

## Run it again

A finished Job doesn't rerun, so delete it first:

```
kubectl delete job trading-bot-dryrun -n trading-bot
kubectl apply -f k8s/job-dryrun.yaml
```

After a code change, repeat step 2 first. After a `.env` change, delete the Secret (`kubectl delete secret bot-env -n trading-bot`) and repeat step 4.

## Clean up

Delete the namespace and everything in it, including the Secret and any running bot:

```
kubectl delete namespace trading-bot
```

Or delete the whole cluster:

```
kind delete cluster --name trading
```
