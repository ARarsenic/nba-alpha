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
| `python main.py scan` | Show upcoming games and prices without opening the ledger. This is the default. | None |
| `python main.py check` | Check settings, OpenRouter access and credits, markets, and game data without running inference or writing trades. | Configuration only |
| `python main.py check --probe` | Send at most one model request for the first eligible game if the provider check passes. Leave the ledger untouched. | Up to one request |
| `python main.py run` | Save signals and send eligible buys to enabled executors. | Inference |
| `python main.py report` | Summarize decisions, execution outcomes, and settled paper returns offline. | None |
| `python main.py status` | Show available cash, reserved funds, realized P&L, and pending positions offline. | None |
| `python main.py settle` | Look up closed markets by condition ID and settle eligible positions. | None |
| `python main.py schedule` | Run analysis at 14:00 and enabled settlement at 02:00 US Eastern time each day. | Inference |

The scheduler runs in the foreground. Press Ctrl+C to stop it. It waits for the next scheduled job and does not replay missed jobs. Run missed jobs manually. When daylight saving time skips 02:00, settlement runs at 03:00. Run only one scheduler to avoid duplicate model requests.

## Execution architecture

```mermaid
flowchart TD
    A[Schedule and market prices] --> B[Game intelligence]
    B --> C[Model analysis]
    C --> D[Strategy and validation]
    D --> E[(signals.db)]
    E -->|BUY| F[Dispatcher]
    F --> G[PaperExecutor]
    G --> H[PaperRisk]
    H --> I[(simulation.db)]
    G -->|Execution outcome| E
    E --> J[Report]
    I --> J
```

Each run analyzes an eligible game at most once. The strategy writes a unique signal ID, both market prices, model name, response, and decision before execution. The journal includes model skips, failed risk checks, and buys rejected by the edge threshold. Invalid responses are logged as errors.

The dispatcher passes the same immutable buy signal to each enabled executor in sequence. Each executor owns its account and risk checks. An executor failure is recorded and the remaining executors still run. Only the paper executor is implemented.

| Setting | Default | Effect |
| --- | --- | --- |
| `PAPER_ENABLED` | `true` | Set to `false` to collect signals without opening or settling paper positions. |
| `LIVE_ENABLED` | `false` | Setting this to `true` rejects execution before inference. |
| `PAPER_INITIAL_BALANCE` | `1000` | Opening balance for a new account. Changing it does not reset an existing account. |
| `PAPER_POSITION_RATIO` | `0.10` | Fraction of available cash per position, greater than zero and at most one. |
| `PAPER_MAX_ORDER_SIZE` | `50` | Maximum stake in simulated units. |
| `PAPER_MIN_ORDER_SIZE` | `2` | Reject smaller stakes. |

The default command remains a read-only scan. Use `run` to generate signals even in analysis-only mode. Repeated runs can reevaluate unfilled games. Games already recorded by all enabled executors are skipped. Restart the scheduler after changing settings.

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
2. Run `check --probe` and look for `Model probe succeeded`. A valid `SKIP` decision also confirms that the model responded.
3. Run `run` once, review `status`, then start `schedule`.

`check --probe`, `run`, and `schedule` can send game data to the configured provider and incur charges. Free models may be rate-limited. The scheduler never switches models automatically.

## Data and paper trading rules

1. **Market selection.** ESPN supplies the schedule. The scanner matches the Eastern date and both teams against active Polymarket Gamma moneyline markets that accept orders. It skips unmatched games. Prices are snapshots and may differ from executable prices.
2. **Game data.** Each run fetches CBS injury reports and FantasyData projected starters on demand. Missing player status or an unrecognized injury table counts as unknown. A lineup requires five distinct names. The game needs injury reports for both teams or complete projected lineups for both teams. Missing optional Cleaning the Glass sections trigger warnings and are omitted from the model input. Check your session and subscription if access is restricted.
3. **Decisions.** The model estimates win probabilities and assesses risk. The application checks the risk decision, team, probability ranges, and probability sum. A simulated buy requires an estimated win probability at least five percentage points above the selected team's price. These estimates are uncalibrated.
4. **Position sizing.** With the default settings, each ledger starts with 1,000 simulated units. A position uses 10% of available cash, capped at 50. Stakes below 2 are skipped. Amounts are stored in cents. Pending positions reserve cash. Unique game and condition IDs prevent duplicate entries.
5. **Settlement.** The market must be closed, both teams must match, and the outcome prices must be 1 and 0. A win earns `stake / entry_price - stake`. A loss costs the stake. Voided, split, or unconfirmed results remain pending. The simulation excludes fees, slippage, and order book depth.

## Storage

The signal journal lives in `data/signals.db`. Paper positions in `data/simulation.db` reference the journal by `signal_id`. Existing positions retain their original balance and have no historical signal ID. For a separate experiment, use `--db data/experiment.db` consistently with `run`, `report`, `status`, `settle`, and `schedule`. Its signal journal is `data/experiment.db.signals.db`.

The report counts decisions per analysis, not per unique game. Paper ROI divides realized P&L by total settled stakes. Pending positions are excluded. The two SQLite files commit separately. If the process stops after a fill but before the outcome is logged, reconcile by signal ID using the paper ledger.

The standalone CLI does not load wallets, authorize funds, or place live orders.

## Development

Inside `nba_alpha/`, `cli.py` handles commands and scheduling, and `pipeline.py` coordinates each run. `feeds.py`, `teams.py`, and `intelligence.py` collect and normalize game data. `llm.py` handles model settings and HTTP requests, `analyzer.py` builds prompts, and `preflight.py` checks provider access. `domain.py` validates decisions and `execution.py` dispatches signals and applies paper risk limits. `signals.py` and `ledger.py` manage the separate SQLite stores.

```powershell
python -m unittest discover -s tests -v
python -m pip install ruff
ruff check nba_alpha tests main.py
ruff format --check nba_alpha tests main.py
```

The tests use fixtures and temporary or in-memory databases. They require no wallet or model credits.
