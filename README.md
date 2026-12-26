# ZenInvest

[![CI](https://github.com/zenouz-ai/zeninvest/actions/workflows/ci.yml/badge.svg)](https://github.com/zenouz-ai/zeninvest/actions/workflows/ci.yml)
[![Tests](https://img.shields.io/badge/pytest-1400%2B%20cases-00c853.svg)](#quick-start)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

> **Disclaimer.** This is a personal, non-commercial research and development
> project maintained in a personal capacity. It is unrelated to and
> independent of my professional employment, generates no commercial revenue,
> and is not affiliated with any employer or registered business. Nothing
> here is financial advice; shared for research and demonstration purposes
> only.

<p align="center">
  <img src="branding/ZenInvest.png" alt="ZenInvest" width="820" />
</p>

**Autonomous investment agent on a Trading 212 Practice account — with hard safety guardrails, a full audit trail, and an honest record of what has and has not worked.**

**Problem.** Markets move faster than any solo operator can reliably track. Signal is buried under filings, headlines, sector rotation, macro shocks, and the emotional bias that comes with discretionary decision-making.

**Solution.** ZenInvest pairs deterministic quantitative ranking and risk rules with an LLM analyst that writes falsifiable thesis memos, executes through Trading 212, and measures itself against an index arm and a rules-only arm under a decision rule frozen before the first fill. Deterministic Python guardrails keep final veto power over capital at risk.

**Where it stands.** The first design (a multi-LLM committee ruling on random ticker samples three times a day) ran live from February to September 2026 and lost money in a rising market; the evidence is published in this repo. Autonomous BUYs have been paused since 2026-09-08. US-14.1 (full-universe ranking) delivered 2026-09-26; the US-14.2 rules-arm GO remains deferred under the 2026-09-29 pre-registered protocol. On **2026-12-13** live operation was paused: the project is kept as a research archive and public showpiece, with a local dashboard against a sanitized fixture. That pause is not a keep / scale / stop decision.

**Why This Repo Exists.** This public repository is a curated mirror of the canonical development repo. It keeps the application code, tests, public-safe workflows, and sanitized documentation needed to understand and run the system locally, while intentionally omitting operator runbooks, deployment specifics, and private infrastructure details.

<p align="center">
  <img src="branding/ZenInvest_Promo.png" alt="ZenInvest project poster: a committee of three AI models and fixed risk rules, with the published result, 37.8% winning trades against about 57% needed to break even" width="760" />
</p>

**Status:** Proof of Concept (`v1.0`) — **paused research archive / showpiece** (2026-12-13). 1,400+ pytest cases, Docker-based local workflows, and an operator dashboard runnable against a sanitized fixture. Roadmap: **62 delivered / 10 pipeline / 72 total (86%)**. After six months of published negative evidence ([Honest AI-Value Review](docs/HONEST_AI_VALUE_REVIEW.md), [arXiv LaTeX](papers/arxiv/)) the project was reshaped into ZEN-2 ([Sophistication Roadmap](docs/SOPHISTICATION_ROADMAP.md)); live cycles are stopped until a new dated review re-opens them.

## Important Notes

- This project is a research / engineering proof of concept, not an investment product.
- Nothing in this repository is financial advice.
- We publish our own broker-practice results honestly, including negative ones: see the [audited field note](docs/HONEST_AI_VALUE_REVIEW.md), its shortened [preprint sources](papers/arxiv/), and the [academic publication plan](docs/ACADEMIC_PUBLICATION_PLAN.md) defining the controls and reproducibility gates required for stronger claims.
- Live trading requires your own credentials, infrastructure choices, and operator judgment.
- Public releases are synchronized from the canonical repo rather than developed directly in this mirror.

## How It Works

**Target pipeline (ZEN-2, being built):**

```text
Daily (no LLM)   Universe -> ranking engine -> industry leaderboard -> shortlist (<= 5 new names) + positions due for review
Daily (LLM)      Analyst pass per name -> thesis memo (thesis, catalyst, horizon, entry, size, invalidation, target, review date)
                 -> optional veto-only skeptic
Deterministic    sizing by confidence x volatility -> risk rules veto or resize the final weight -> Trading 212 execution -> stop at invalidation
Exits            invalidation | trend break after min hold | target | review-date re-read     (no time-based sells)
Scheduled        rebalance at the frozen cadence (shared with the Rules arm); weekly post-mortem -> lessons -> next analyst pass
Always           Index arm + Rules arm simulated alongside; Experiment page; frozen keep / scale / stop rule
```

**Running pipeline (legacy, until replaced):** autonomous BUYs are paused from 2026-09-08; exits, stops, broker reconciliation, and reports keep running while the book closes. A weekday ranking job at 07:30 America/New_York writes a research rank and does not place orders. The legacy orchestration it replaces:

```text
Orchestrator (configurable intraday and standard schedules)
  ├── Market Data Agent    → yfinance + Finnhub + Alpha Vantage + macro intelligence
  ├── Universe Screener    → sector-balanced, cap-tiered candidate discovery
  ├── Strategy Agent       → momentum + mean reversion + factor + LLM synthesis
  ├── Moderation Panel     → adversarial review and risk challenge (multi-turn debate)
  ├── Risk Agent           → deterministic Python guardrails with veto power
  ├── Opportunity Agent    → queueing, prioritisation, and BUY selection
  ├── Execution Agent      → broker market/limit/stop order workflows
  ├── Refresh Lane         → broker sync, stop maintenance, freshness updates
  ├── Notification Agent   → Slack + email alerts with fail-open delivery
  └── Journal & Reporting  → runs, trade journals, costs, outcomes, reports
```

Each legacy cycle starts with market and macro context, screens a fresh candidate set, synthesizes a thesis, debates it across multiple models, applies deterministic risk rules, ranks opportunities, executes through the broker integration, and records the full chain for later review.

The refresh lane keeps the system grounded in broker truth between full strategy cycles by syncing orders, warming held-name data, and maintaining protective stops without screening new instruments.

**State Machine:** `ACTIVE -> CAUTIOUS -> HALTED`

### What survives from v1 and why it matters

- Deterministic risk rules that no LLM can override, cost budgets with graceful degradation, kill switches on every component
- Trading 212 execution with broker-truth reconciliation, protective stops, and a BUY denial list
- Agentic research tools (web, news, sector, SEC, macro) with budgets and a per-call audit trail
- Proactive macro regime detection as a top-down input
- A complete audit trail (decisions, risk checks, orders, costs) in SQLite, an operator dashboard, Slack commands, notifications
- An audited negative-result working paper with figures rebuilt from committed fixtures

## Tech Stack

- **Language & runtime:** Python `3.11`, Poetry, `asyncio` + `httpx`
- **Backend & orchestration:** FastAPI, APScheduler, SQLAlchemy + SQLite, Alembic
- **LLMs:** Anthropic Claude (analyst / legacy strategy), OpenAI GPT (veto-only skeptic / legacy moderator), Google Gemini (legacy moderator, removed with the committee); pins in `config/settings.yaml`
- **Market data & research:** yfinance, Finnhub, Alpha Vantage, Brave, Tavily, SEC EDGAR
- **Research export:** PyArrow parquet of outcomes, memos, and post-mortems (legacy shadow-ML and memory stack scheduled for removal)
- **Frontend:** React 18 + TypeScript, Vite, Tailwind, Recharts/D3, Mermaid
- **Infra & ops:** Docker Compose, nginx, Slack + SMTP, Rich logging

## Evidence and the redesign

- **What the first six months showed.** 278 realized closes, a 37.8% win rate against a ~57% break-even, negative 30-day expectancy in 23 of 24 weekly points, and a loss on capital while the index rose. The committee approved 96% of proposals. Positions held over 12 days won 65%; under 12 days, 28%. See [Honest AI-Value Review](docs/HONEST_AI_VALUE_REVIEW.md).
- **What ZEN-2 changes.** The LLM only reads the top of a deterministic full-universe ranking; every position carries a thesis with an invalidation level and a review date; one analyst pass a day; 8–15 positions; no time-based sells; an index arm and a rules-only arm run alongside on the same universe and costs; a rules-only backtest on the real universe is the GO gate; a keep / scale / stop rule is frozen before the first fill and applied six months later.
- **What was closed.** Evolution engine automation, calibration, shadow ML and RL, vector/graph memory, the committee-debate ablation, MLflow, parked signals, and an early arXiv submission.

Details: [Architecture](docs/ARCHITECTURE.md) · [Sophistication Roadmap](docs/SOPHISTICATION_ROADMAP.md).

## API Ecosystem

| API | Role | Why It Matters |
|-----|------|----------------|
| **Trading 212** | Order execution on Practice/Demo | Safe autonomous trading with market, limit, stop-loss, and cancel workflows |
| **Anthropic Claude** | Analyst (ZEN-2) / strategy synthesis (legacy) | Writes the thesis memo per shortlisted name with tool-using research |
| **OpenAI GPT** | Veto-only skeptic (ZEN-2) / skeptical moderator (legacy) | Tries to falsify a memo; can only say no |
| **Google Gemini** | Legacy risk moderator | Removed with the committee under ZEN-2 |
| **yfinance** | OHLCV, indicators, fundamentals | Baseline market data for screening, signals, and company context |
| **Finnhub** | Analyst recs, insider sentiment, macro headlines | Adds qualitative and headline-driven context that raw prices miss |
| **Alpha Vantage** | News sentiment, sector performance | Brings ticker-level sentiment extraction and sector rotation signals |
| **Brave Search** | Primary web research provider | Powers real-time agentic research when the committee needs live context |
| **Tavily** | Fallback web research provider | Adds redundancy and structured extraction when Brave is unavailable |
| **SEC EDGAR** | Filing search | Gives the strategy and moderators direct access to primary-source filings |

## Agentic Research

The analyst (and, in the legacy pipeline, the two moderators) can call `web_search`, `news_search`, `sector_search`, `sec_search`, and `macro_search` before writing a memo or verdict.

Research is budgeted, not unbounded. Provider routing, caching, and audit logs make it possible to inspect exactly how research influenced a decision from the dashboard or API.

Deep dive: [Agentic Research](docs/AGENTIC_RESEARCH.md)

## Proactive Macro Intelligence

Macro intelligence runs on its own schedule, derives a live market regime such as `RISK_ON`, `RISK_OFF`, or `NEUTRAL`, and feeds it to the ranking engine and analyst pass (legacy: strategy and moderation prompts) before trades are sized.

The result is visible operationally in the dashboard through regime history, macro headlines, sector snapshots, and action-plan context that are persisted rather than treated as ephemeral prompt text.

Architecture details: [Architecture](docs/ARCHITECTURE.md)

## Dashboard & Operator Interface

ZenInvest ships with a broad dashboard surface spanning portfolio, runs, universe, opportunity queue, insights, order management, costs, chat, world-news context, roadmap visibility, and evolution planning. The React frontend and FastAPI backend expose portfolio state, orders, decisions, opportunity ranking, costs, and real-time activity from the running system.

Operator routes are authenticated; public routes are intentionally sanitized. Slack extends the same control surface into conversational trading with multi-turn review, confirm, reject, cancel, and planner-backed trade flows.

Interface docs: [Dashboard](docs/DASHBOARD.md) and [Conversational Trading Workflow](docs/CONVERSATIONAL_TRADING_WORKFLOW.md)

## Repository Layout

The public mirror keeps stable entrypoints at the root while separating source, documentation, branding, tests, and generated local output:

- `src/` — agent runtime, orchestrator, scheduler, data models, backtesting, and research-only learning code
- `dashboard/` — FastAPI operator API and React/Vite frontend
- `docs/` — public-safe architecture, setup, dashboard, research, roadmap, and workflow documentation
- `papers/` — shortened arXiv LaTeX for the honest AI-value review (canonical markdown: `docs/HONEST_AI_VALUE_REVIEW.md`)
- `config/` — default settings and `.env` example for local runs
- `branding/` — public ZenInvest visual identity used by the README and dashboard
- `tests/` — pytest coverage using in-memory SQLite by default
- `backtests/` — backtest configs and scenarios; generated results belong under `backtests/results/`
- `data/`, `logs/`, `journals/`, and `backtests/results/` — generated local/runtime outputs; do not commit them

## Quick Start

### Prerequisites

- Python `3.11–3.13` (3.11 recommended)
- [Poetry](https://python-poetry.org/docs/#installation)
- Core API keys in a project-root `.env` copied from `config/.env.example`

### Install

```bash
git clone https://github.com/zenouz-ai/zeninvest.git
cd zeninvest
poetry install
cp config/.env.example .env
poetry run alembic upgrade head
```

### Run a Dry Cycle

```bash
poetry run python -m src.orchestrator.main --dry-run
```

### Run the Scheduler

```bash
poetry run python -m src.scheduler.scheduler
```

Full setup, env vars, frontend tooling, and troubleshooting: [Local Setup](docs/LOCAL_SETUP.md)

## Backtesting

```bash
poetry run python -m src.backtesting.main --config backtests/rules_arm.yaml
poetry run python -m src.backtesting.main --config backtests/rules_arm.yaml --walk-forward
poetry run python -m src.backtesting.main --synthetic --output-dir backtests/results/run1
```

Backtesting guide: [Backtesting](docs/BACKTESTING.md)

## Schedule

| Job | When | Notes |
|-----|------|-------|
| Universe ranking | Mon-Fri `07:30` America/New_York | Research rank only. Does not place orders. First cached full-universe rank: 2026-09-26 (US-14.1 delivered). |
| Analysis cycles | Mon-Fri | Configurable intraday and standard schedules — autonomous BUYs paused from 2026-09-08 |
| Refresh lane | Mon-Fri around analysis cycles + weekend refresh | Broker truth sync, data freshness, stop maintenance, pending-order cleanup |
| Daily snapshot | Daily | Portfolio snapshot plus daily report |
| Weekly report | Weekly | End-of-week summary |
| Instrument refresh | Periodic | Tradable universe refresh from broker metadata |
| Strategy episode scan | Daily | Publishes strategy-attribution episodes from git-backed history |

Scheduling architecture and config semantics: [Architecture](docs/ARCHITECTURE.md)

## Docker

```bash
docker compose up -d --build
docker compose logs -f investment-agent
docker compose logs -f dashboard
docker compose logs -f slack-listener
docker compose logs -f nginx
```

This public repo keeps local/runtime Docker workflows. Production deployment runbooks and infrastructure specifics are intentionally omitted from the public mirror.

## Safety Guardrails

These rules are deterministic Python and remain final even when every LLM agrees. Current defaults come from `config/settings.yaml` and are configurable:

- No single stock above `20%` of portfolio
- No single sector above `40%`
- Portfolio average pairwise correlation below `0.7`
- Drawdown-based transitions into `CAUTIOUS` and `HALTED`
- Volatility-aware sizing caps when `VIX` rises
- Daily loss halts that block new buys
- Cash floor protection
- Position-count discipline once invested (a minimum floor and a concurrent-holdings ceiling for diversification)
- `CAUTIOUS` mode restrictions on new `BUY` actions

## Cost Management

ZenInvest tracks LLM and research spend per call and enforces daily plus monthly budgets. When budgets tighten, the system degrades gracefully instead of failing unpredictably.

## Public Repo Scope

The public repo keeps:

- source code
- tests
- public CI and security workflows
- local setup and architecture docs
- sanitized dashboard, research, and workflow docs

The public repo does **not** include:

- private deployment runbooks
- organization-specific infrastructure details
- mirror token workflows
- internal launch planning or operator-only operations docs

See [Public Repo Scope](docs/PUBLIC_REPO_SCOPE.md).

## Project Evolution

Roadmap: **62 delivered / 10 pipeline / 72 total (86%)**. Programme **ZEN-2** (paused 2026-12-13): close-out and BUY pause → full-universe ranking → rules-arm backtest (GO gate, still deferred) → control arms → thesis memos → position ledger → one daily cycle → lessons loop → experiment page with a frozen rule → legacy removal → docs and paper refresh → six-month keep / scale / stop decision. [Sophistication Roadmap](docs/SOPHISTICATION_ROADMAP.md) · [Honest AI-Value Review](docs/HONEST_AI_VALUE_REVIEW.md).

## Documentation Index

- [Honest AI-Value Review](docs/HONEST_AI_VALUE_REVIEW.md) — working paper: first-hand deployment evidence + literature review of LLM value claims (canonical); [arXiv LaTeX sources](papers/arxiv/)
  - https://github.com/zenouz-ai/zeninvest/blob/main/docs/HONEST_AI_VALUE_REVIEW.md · https://github.com/zenouz-ai/zeninvest/tree/main/papers/arxiv
  - No arXiv ID; the submission decision follows the ZEN-2 six-month result
- [Academic Publication Plan](docs/ACADEMIC_PUBLICATION_PLAN.md) — evidence gates for a power-calibrated, reproducible empirical paper
- [Architecture](docs/ARCHITECTURE.md) — pipeline, data flow, scheduling, dashboard/API topology
- [Agentic Research](docs/AGENTIC_RESEARCH.md) — tool-use architecture, provider routing, budgets, audit model
- [Dashboard](docs/DASHBOARD.md) — frontend/backend architecture, page map, UX, public/private split
- [Conversational Trading Workflow](docs/CONVERSATIONAL_TRADING_WORKFLOW.md) — Slack and dashboard multi-turn trading flows
- [Backtesting](docs/BACKTESTING.md) — engine, walk-forward validation, promotion report
- [Failure Modes](docs/FAILURE_MODES.md) — error-code taxonomy, triggers, and remediation
- [Local Setup](docs/LOCAL_SETUP.md) — install, env vars, tests, frontend runtime, troubleshooting
- [Sophistication Roadmap](docs/SOPHISTICATION_ROADMAP.md) — public backlog and delivery status
- [Public Repo Scope](docs/PUBLIC_REPO_SCOPE.md) — what stays public and what intentionally does not
- [Brand Guide](branding/BRAND.md) — ZenInvest visual system

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) for setup, conventions, and PR expectations.

## Security

Report vulnerabilities through [SECURITY.md](SECURITY.md). Do not open public issues for security disclosures.

## License

MIT. See [LICENSE](LICENSE).
