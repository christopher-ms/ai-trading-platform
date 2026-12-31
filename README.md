# AI Trading Bot (paper trading on AWS)

## What it is
A Python bot that checks 14 stocks every hour during US market hours, asks Claude (Haiku) for a structured BUY / SELL / HOLD signal, and places paper trades on Alpaca only if the signal passes a set of risk checks. I built it as a portfolio and learning project to practice running a real service on AWS: containers, CI/CD, infrastructure as code, and monitoring. It trades a paper account with no real money, and the strategy itself is unproven (see Honest limits).

## How it works
```mermaid
flowchart LR
  subgraph Cycle["Hourly trading cycle (EC2 container)"]
    D["yfinance prices + Finnhub news"] --> I["Local indicators (MA, RSI, MACD)"]
    I --> S["Claude Haiku signal: action, confidence, risk"]
    S --> G["Risk gates: confidence, daily loss limit, trade cap, position cap"]
    G --> A["Alpaca paper order + backup stop"]
  end
  DB[("DynamoDB: risk state, stops, trade history")]
  G <--> DB
  A --> DB
  subgraph Mon["Monitoring"]
    L["Log file"] --> CW["CloudWatch Logs"] --> M["Metric filter + alarm"] --> N["SNS email"]
  end
  Cycle --> L
  subgraph CI["Build pipeline"]
    P["Push to GitHub"] --> T["Actions: 90 unit tests"]
    T --> O["OIDC: temporary AWS credentials"]
    O --> R["Build image, push to ECR (tag = commit SHA)"]
  end
  R -. "server pulls image" .-> Cycle
```

One cycle: the bot pulls price history (yfinance) and recent headlines (Finnhub) for each ticker, computes technical indicators locally, and sends them to Claude Haiku, which returns a structured signal (action, confidence, reasoning, risk level). The signal then has to pass the risk gates: minimum confidence of 0.70, a daily loss limit, a daily trade cap, and a cap of 5 open positions. If it passes, the bot places a market order on Alpaca's paper API along with a backup stop order held at Alpaca. Each cycle also checks open positions against a -5% stop-loss (moved to breakeven after a +10% gain) and a +15% take-profit. Daily risk state, trailing stops, and trade history live in four DynamoDB tables, so a restart doesn't reset the day's limits. The defaults come from a single RISK_LEVEL dial in src/config.py (currently 0.5): a 2% daily loss limit, at most 10 trades a day, and position sizes that scale with confidence (up to 10% of the portfolio).

## Design decisions
### DynamoDB for state
- Chose: four DynamoDB tables (daily risk state, trailing stops, monitoring state, trade history).
- Rejected: keeping state in memory or in a file on the server.
- Why: a restart would otherwise forget how many trades were made today, whether the daily loss limit was hit, and where the trailing stops are. With state in DynamoDB the container is disposable: a replacement starts in about 7 seconds with the same limits.
- Cost: one more AWS dependency to permission and pay for (on-demand billing, small). If DynamoDB is unreachable the bot logs warnings and keeps running without persisted state.

### OIDC instead of stored keys
- Chose: GitHub Actions authenticates to AWS with OIDC. GitHub issues a short-lived signed token, an IAM trust policy accepts it only from this repo's `main` branch, and AWS returns temporary credentials.
- Rejected: long-lived IAM access keys stored as GitHub secrets.
- Why: there is no permanent secret to leak, and the role can only be used by builds of `main`.
- Cost: more setup, and it's fiddly to debug. The role matches on an exact token claim, so adding an `environment:` key to the workflow changes the claim and the role refuses it.

### Containers instead of venv + systemd
- Chose: a Docker image built in CI, stored in ECR with an immutable tag per commit, and run on EC2 under systemd with a 450 MB memory cap.
- Rejected: running the source in a Python virtualenv directly on the server. That setup is still installed but disabled, as a rollback path.
- Why: every build is repeatable (pinned dependencies), the same image runs on a laptop, the server, and a local Kubernetes cluster, and rolling back means pointing at an older image tag.
- Cost: more moving parts (Docker, ECR, image pulls), and a small instance has tight memory, which is why the container has a hard limit.

## What broke and what I learned
- Unexplained restarts at night: traced to an unattended-upgrades libc6 update that restarts the service. My first theory (a Docker restart) was wrong; the journal showed otherwise. Accepted as harmless because recovery is seconds and state is in DynamoDB. One earlier restart (Oct 24) is still unexplained. Details: `docs/ISSUES.md` (issue 26).
- Backup stop orders held at Alpaca filled on their own within 90 seconds of the open on Dec 16, which confirmed that stops hold independently of the server. Details: `docs/ISSUES.md`.
- Full history of changes and decisions: `docs/PROJECT_LOG.md`.

## Honest limits
- The strategy is unproven. Signals rarely reach the 0.70 threshold, and every position closed so far was stopped out at a loss. I make no performance claims.
- I have not yet seen the bot place its own order or exit through the container in live trading, and I have not yet observed the "restored state" log line after a deliberate restart.
- Terraform covers ECR, the IAM role and instance profile, the log group, alerts, and the DynamoDB tables. The EC2 instance, two IAM policy documents, and the security group are still hand-made.
- The SSH rule on the security group is tied to my home IP.
- Deploys are manual: the server pulls a new image and the service is restarted by hand.
- `docs/DEPLOY.md` still describes the old venv deploy and is out of date. The current deploy is the image-based flow in [Running it](#running-it).
- Kubernetes is local only: manifests in `k8s/`, verified with a dry-run Job on a kind cluster. The live bot runs under systemd, not Kubernetes. It is a singleton, so running a second live copy would double-trade.
- Single instance, paper money only.

## Running it
- **Build and publish:** pushing to `main` runs the unit tests, then builds the image and pushes it to ECR tagged with the commit SHA, using OIDC for AWS access.
- **Deploy:** the server (pull-only IAM role) pulls the new image, `/etc/trading-bot/image.env` is updated to that tag, and `trading-bot-docker.service` is restarted.
- **Try it locally (dry run, no orders):**
  ```
  docker build -t trading-bot:local .
  docker run --rm --env-file .env -e DYNAMODB_ENABLED=false trading-bot:local
  ```
  The image defaults to `--dry-run`, so running it without arguments can't place orders.
- **Kubernetes (local):** see `k8s/README.md`.

## Local development
```
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and set:

- [Finnhub](https://finnhub.io/) key, for live quotes and company news
- [Alpaca](https://alpaca.markets/) paper trading API key/secret, for trade execution
- [Anthropic](https://www.anthropic.com/) API key, for the Claude signals

```
FINNHUB_API_KEY=your_finnhub_api_key_here
ALPACA_API_KEY=your_alpaca_paper_api_key_here
ALPACA_SECRET_KEY=your_alpaca_paper_secret_key_here
ANTHROPIC_API_KEY=your_anthropic_api_key_here
DYNAMODB_ENABLED=false
```

Finnhub's free tier does not include historical price candles for US stocks, so this system uses `yfinance` for the multi-day price history the technical indicators need; Finnhub is used only for a real-time price quote at order time and for company news.

Run the loop locally with `python -m src.main` (add `--dry-run` for one cycle with no orders). It runs one cycle every `RUN_INTERVAL_MINUTES` (set in `src/config.py`, currently 60), and outside regular US market hours a cycle is a no-op.

## Code map
- `src/config.py` defines every risk parameter and a master `RISK_LEVEL` dial (0.0-1.0) that derives most of them via `compute_risk_params()`; the open-position cap, the breakeven trigger, and the confidence tiers are fixed.
- `src/trading/risk.py` defines `TradingSignal` (`action`, `symbol`, `confidence`, `reasoning`, `risk_level`) and the risk rules: minimum confidence, position sizing, daily trade cap, open-position cap, daily loss limit, and market hours.
- `src/trading/positions.py` monitors open positions every cycle and exits any that hit their stop-loss, take-profit, or trailing-stop level.
- `src/trading/executor.py` takes an approved signal and places it as a market order on Alpaca's paper API.
- `src/utils/monitoring.py` tracks API call volume and rate-limit usage, Claude token usage, and Alpaca order outcomes; runs a health check at the start of every cycle; and logs a daily summary.
- `terraform/` holds the infrastructure code; `k8s/` holds the local Kubernetes manifests; `docs/` holds the project log and issue write-ups.