# NBA Alpha

English | [Simplified Chinese](README.zh-CN.md)

NBA Alpha scans upcoming NBA games and displays Polymarket moneyline prices for the current US Eastern date. The default scan is read-only and needs no API key. For paper trading, an optional model analyzes injuries, projected starters, and team statistics. SQLite tracks simulated positions and results.

## Quick start on Windows

Use Python 3.11 or later. Run these commands from the project root. Skip the first line if you already have a virtual environment.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

The examples below assume the virtual environment is active. You can also replace `python main.py` with `python -m nba_alpha`.

## Commands

| Command | What it does | Model access |
| --- | --- | --- |
| `python main.py books` | Inspect both sides of upcoming markets, including top-of-book size and estimated taker fee per 100 shares. No ledger writes. | None |
| `python main.py scan` | Show upcoming games and prices without opening the ledger. This is the default. | None |
| `python main.py check` | Check settings, OpenRouter access and credits, markets, and game data without running inference or writing trades. | Configuration only |
| `python main.py check --probe` | Send at most one model request for the first eligible game if the provider check passes. Leave the ledger untouched. | Up to one request |
| `python main.py run` | Create or reuse an independent prediction, then evaluate the latest prices. | On cache miss |
| `python main.py reprice` | Recheck evidence and prices. Only valid saved forecasts can open simulated positions. | None |
| `python main.py report` | Summarize decisions, execution outcomes, and settled paper returns offline. | None |
| `python main.py status` | Show available cash, reserved funds, realized P&L, and pending positions offline. | None |
| `python main.py settle` | Look up closed markets by condition ID and settle eligible positions. | None |
| `python main.py schedule` | Run at 14:00, reprice every 15 minutes until midnight, settle at 02:00 US Eastern. | Inference |

The scheduler runs in the foreground. Press Ctrl+C to stop it. It waits for the next scheduled job and does not replay missed jobs. Run missed jobs manually. When daylight saving time skips 02:00, settlement runs at 03:00. Run only one scheduler to avoid duplicate model requests.

## Independent forecasts

The model sees the teams, start time, injuries, projected starters and available basketball statistics. It returns probabilities, confidence, data quality, uncertainty factors, key factors and a brief explanation. Prices, fees, account balances, positions and trading thresholds stay outside the model request. The initial Gamma lookup filters eligible fixtures. Python fetches prices again after the forecast is saved.

To start a fresh experiment without mixing past trades into ROI, use the same custom path for all commands.

```bash
python main.py run --db data/trial.db
python main.py reprice --db data/trial.db
python main.py report --db data/trial.db
python main.py settle --db data/trial.db
```

| Setting | Default | Meaning |
| --- | --- | --- |
| `PREDICTION_TTL_MINUTES` | 240 | Validity starts before inference and ends at the earlier of expiry or tipoff. Repricing never extends it. |
| `REPRICE_INTERVAL_MINUTES` | 15 | Polling interval after 14:00 Eastern. Set to 0 to disable scheduled rechecks. |
| `PREDICTION_AUTO_REFRESH` | false | When enabled, scheduled rechecks use `run` and can incur additional inference charges. |

`run` checks the latest forecast against the fixture, market identity, basketball snapshot, prompt version and model settings. Changed evidence, including lineups and injuries, invalidates the forecast. Price changes alone do not. `reprice` needs no model credentials. It uses the last saved model, checks the current evidence, and skips missing, invalid or expired forecasts. Run `run` to refresh them. Exit code 2 from `reprice` means the prediction database is missing.

## Execution architecture

```mermaid
flowchart TD
    A[Eligible fixtures] --> B[Basketball data]
    B --> C[Independent prediction]
    C --> P[(predictions.db)]
    P --> D[Python strategy]
    Q[Fresh Gamma prices] --> D
    D --> E[(signals.db)]
    E -->|BUY| F[Dispatcher]
    F --> K[RealisticExecutor]
    K --> L[Fresh CLOB book and fees]
    L --> M[Depth and exposure limits]
    M --> N[(realistic.db)]
    N --> J
    K -->|Execution outcome| E
    F --> G[PaperExecutor]
    G --> H[PaperRisk]
    H --> I[(simulation.db)]
    G -->|Execution outcome| E
    E --> J[Report]
    I --> J
```

Each price evaluation produces a separate signal linked to its forecast by `prediction_id`. The journal saves both prices, the selected team, the response and the decision before execution. Invalid model responses are logged as errors and cannot open positions.

The dispatcher passes the same immutable buy signal to each enabled executor in sequence. Each executor owns its account and risk checks. An executor failure is recorded and the remaining executors still run. Both executors are simulations. No private key or trading account is required.

| Setting | Default | Effect |
| --- | --- | --- |
| `PAPER_ENABLED` | `true` | Enable the ideal Gamma-price account. |
| `REALISTIC_ENABLED` | Same as `PAPER_ENABLED` when omitted | Enable the independent order-book account. Set both paper switches to `false` for analysis only. |
| `LIVE_ENABLED` | `false` | Setting this to `true` rejects execution before inference. |
| `PAPER_INITIAL_BALANCE` | `1000` | Opening balance for a new account. Changing it does not reset an existing account. |
| `PAPER_POSITION_RATIO` | `0.10` | Fraction of available cash per position, greater than zero and at most one. |
| `PAPER_MAX_ORDER_SIZE` | `50` | Maximum stake in simulated units. |
| `PAPER_MIN_ORDER_SIZE` | `2` | Reject smaller stakes. |

The default command remains a read-only scan. Use `run` to generate signals even in analysis-only mode. If either enabled account has no fill for a game, a new run may call the model again and incur another inference charge. Accounts that already filled the game skip the new signal. Restart the scheduler after changing settings.

## Order-book simulation

Install the updated dependencies before running the scheduler. The [official Python SDK](https://docs.polymarket.com/getting-started/python) is pinned in `requirements.txt`. If a mirror lacks it, use the official PyPI index.

```bash
.venv/bin/python -m pip install -r requirements.txt --index-url https://pypi.org/simple
.venv/bin/python main.py books
.venv/bin/python main.py report
```

The ideal account buys at the refreshed Gamma reference. For each eligible buy the realistic account rechecks the market, maps the selected team to its asset, and reads the current public CLOB book. It rejects mismatched, closed, delayed, stale, crossed, or one-sided markets. Each valid book snapshot, policy, and fill estimate is saved with the signal ID in `data/realistic.db` (or `<custom-db>.realistic.db`). An invalid or unavailable book never falls back to a Gamma fill.

**Fees.** Read the [market fee schedule](https://docs.polymarket.com/market-data/market-details) for every attempt. Only an explicit fee exemption gives zero rate. Unknown fee settings or unsupported curves fail closed. For standard exponent-one taker fees, estimate each consumed price level using [the official formula](https://docs.polymarket.com/trading/fees), `shares * rate * price * (1 - price)`, rounded half-up to five decimals. A rate of 0.05 at 0.40 costs 1.20 for 100 shares. The total simulated debit is 41.20 before optional fixed costs, giving a break-even probability of 0.412. Rebates are not assumed.

The engine walks asks in ascending order, rounds quantities down to 0.01 shares, and checks both the market share minimum and configured minimum notional. It rejects levels below the fee-adjusted edge threshold. The final check includes fixed costs. The budget covers notional **plus** fees and fixed costs. The depth participation cap applies to notional alone. Spread and slippage are reflected in the execution price and never deducted twice.

| Variable | Default | Meaning |
| --- | --- | --- |
| `BOOK_PARTICIPATION` | 0.05 | Maximum fraction of eligible ask notional and nearby bid shares. Exit depth is a capacity check, not a guaranteed sale. |
| `BOOK_MAX_SLIPPAGE` | 0.01 | Absolute price band above the initial reference and below the best bid for exit depth. |
| `BOOK_MAX_SPREAD` | 0.02 | Maximum absolute ask minus bid. |
| `BOOK_MIN_NET_EDGE` | 0.05 | Minimum model probability minus all-in cost per share, in addition to the raw strategy filter. |
| `BOOK_MAX_AGE_SECONDS` | 15 | Maximum book age at sizing. Keep the host clock synchronized. |
| `BOOK_MAX_OPEN_RATIO` | 0.30 | Cap on pending costs as a fraction of opening capital. |
| `BOOK_DAILY_LOSS_RATIO` | 0.15 | Cap on pending costs plus losses settled today in US Eastern time, divided by opening capital. Wins do not offset losses. |
| `BOOK_FIXED_COST` | 0 | Optional extra cost per filled position. No automatic gas, model, bridge, or redemption charges. |

These settings are simulation assumptions. The realistic ledger stores integer millionths. A winning share pays one unit. Realized P&L equals payout minus the total debit. Open positions reserve the full debit. Snapshots cannot reproduce individual matches, queue priority, cancellations, or exact per-match rounding.

`report` separates gross P&L, trading fees, fixed costs, and net P&L for settled positions. The `Matched signals` line includes open and settled fills with the same signal ID in both accounts. It compares the realistic share quantity at the reference price and at simulated execution prices, then adds fees and fixed costs. This isolates execution costs from differences in sizing and game selection.

## Model configuration

Use [.env.example](.env.example) as a reference for your local `.env` file. Keep existing credentials private. The model must support OpenAI-compatible Chat Completions and JSON object output.

| Variable | Purpose | Default |
| --- | --- | --- |
| `LLM_BASE_URL` | API base URL. The client appends `/chat/completions`. | `https://openrouter.ai/api/v1` |
| `LLM_API_KEY` | Credential for the selected endpoint. | Required for remote endpoints |
| `LLM_MODEL` | Model identifier. | Required for model commands |
| `LLM_TIMEOUT` | Request timeout in seconds. | `60` |
| `LLM_TEMPERATURE` | Sampling temperature from 0 to 2. | `0.2` |
| `LLM_MAX_TOKENS` | Maximum output tokens. | Provider default when blank |
| `CTG_SESSION_ID` | Optional Cleaning the Glass session ID for matchup statistics. | Disabled when blank |

Remote endpoints require HTTPS. Loopback endpoints allow HTTP and an empty key. When switching providers, update `LLM_API_KEY` along with the endpoint.

### Before scheduling

1. Run `check`. OpenRouter checks do not consume inference credits. If the key cannot read the account balance, the CLI prints a warning. For custom endpoints, only local settings are validated. Exit code 1 indicates an error. Code 2 means no eligible game was available for verification.
2. Run `check --probe` and look for `Model probe succeeded` with both team probabilities. This probe does not populate the prediction cache.
3. Run `run` once, review `status`, then start `schedule`.

`check --probe`, `run`, and `schedule` can send game data to the configured provider and incur charges. Free models may be rate-limited. The scheduler never switches models automatically.

## Data and paper trading rules

1. **Market selection.** ESPN supplies the schedule. The scanner matches the Eastern date and both teams against active Polymarket Gamma moneyline markets that accept orders. It skips unmatched games. Prices are snapshots and may differ from executable prices.
2. **Game data.** Each run fetches CBS injury reports and FantasyData projected starters on demand. Missing player status or an unrecognized injury table counts as unknown. A lineup requires five distinct names. The game needs injury reports for both teams or complete projected lineups for both teams. Missing optional Cleaning the Glass sections trigger warnings and are omitted from the model input. Check your session and subscription if access is restricted.
3. **Decisions.** Python validates the probabilities and skips low-quality data. Confidence is recorded for analysis. Python selects the larger probability minus price difference and requires at least five percentage points. The realistic account also enforces the net edge after execution costs.
4. **Position sizing.** With the default settings, each ledger starts with 1,000 simulated units. A position uses 10% of available cash, capped at 50. Stakes below 2 are skipped. The ideal ledger uses cents. Pending positions reserve cash. Unique game and condition IDs prevent duplicate entries.
5. **Settlement.** The market must be closed, both teams must match, and the outcome prices must be 1 and 0. A win earns the number of shares minus total entry costs. A loss costs the full debit. Voided, split, or unconfirmed results remain pending. Only the ideal account ignores fees, slippage, and depth.

## Storage

The prediction archive lives in `data/predictions.db` or `<custom-db>.predictions.db`. It stores the input snapshot, model settings without credentials, prompt version, response and timestamps. The journal is `data/signals.db` or `<custom-db>.signals.db`. Paper positions in `data/simulation.db` reference the journal by `signal_id`. Existing positions keep their balances and settlement behavior. Older signals have no prediction ID.

`settle` records confirmed outcomes even for forecasts without trades. `report` counts the first forecast per game and market once when computing the binary Brier score and log loss for the home team. Lower values indicate smaller prediction errors. Repeated price evaluations do not increase the sample size.

The report counts each analysis separately. ROI divides realized P&L by settled costs and excludes pending positions. The realistic account includes fees and fixed costs in that denominator.

`status` and `report` open existing files read-only. For each enabled account, `report` matches the journal's `FILLED` outcomes against ledger positions by signal ID. A missing position or outcome prints the affected IDs and returns exit code 1. Unlinked historical positions are excluded. Each SQLite file commits separately, so rerun after any active execution finishes before investigating a mismatch. The check never repairs data automatically.

The standalone CLI does not load wallets, authorize funds, or place live orders.

## Development

The entry points are `main.py` and `python -m nba_alpha`. In `nba_alpha/`, `cli.py` wires the services, `config.py` loads execution settings, `scheduler.py` calculates job times, and `pipeline.py` coordinates analysis and settlement.

| Package | Responsibility |
| --- | --- |
| `domain/` | Games, markets, predictions, signals and simulated order values |
| `providers/` | ESPN, CBS, FantasyData, Cleaning the Glass and team names |
| `providers/polymarket/` | Gamma quotes and resolution, CLOB snapshots, optional public WebSocket subscriptions |
| `intelligence/` | Collect daily data, select game records and validate coverage |
| `prediction/` | Model settings, prompt, inference and preflight checks |
| `strategy/` | Validate predictions, evaluate edge, estimate fills and calculate fees |
| `risk/` | Order sizing, exposure, daily loss limits and order-book constraints |
| `execution/` | Dispatch the shared signal and run independent paper accounts |
| `storage/` | SQLite transactions for signals, orders and positions |
| `reporting/` | Performance, matched costs and journal reconciliation |
| `wallet/` | Future signer and keystore interfaces only |

The optional `market_events` adapter takes an SDK `AsyncPublicClient` and asset IDs. It closes the subscription on exit. The scheduled simulation still fetches a fresh CLOB snapshot for each eligible buy. `execution/live.py` rejects live mode before inference. No signing or live execution is implemented.

```powershell
python -m unittest discover -s tests -v
python -m pip install ruff
ruff check nba_alpha tests main.py
ruff format --check nba_alpha tests main.py
```

The tests use fixtures and temporary or in-memory databases. They require no wallet or model credits.
