---
title: Backtesting Engine
tags: [backtesting, validation, zen-2]
status: active
last_updated: 2026-09-29
user_stories: [US-14.2]
related: [ZEN2_IMPLEMENTATION_GUIDE.md, SOPHISTICATION_ROADMAP.md, reviews/2026-09-29-rules-arm-gate-adoption.md]
---

# Rules-arm backtest

The backtest replays the deterministic Rules policy on daily bars. The live Rules arm imports the same `RulesPolicy`. There is no SMA demo and no LLM. The pre-registered protocol is [the 2026-09-29 adoption note](reviews/2026-09-29-rules-arm-gate-adoption.md). This page describes the harness. It does not record a GO.

## What is being tested

Entries are evaluated every weekday. A name is bought only when it is a point-in-time S&P 500 member, it ranks inside `arms.rules_rank_n`, and a free slot and the daily entry cap allow it. `arms.rebalance_cadence` only corrects weight drift on names already held. Exits are the invalidation stop (`entry − ledger.atr_stop_mult × ATR(14)`, clamped to the configured stop band), a trend break after `ledger.min_hold_trading_days`, a rank worse than `arms.rules_exit_rank_mult` × `rules_rank_n` after that same hold, or leaving the index.

A rename in `backtests/identity_map_sp500.csv` is one series. The position changes ticker and does not create a trade. When two held classes become one ticker on the same day, their quantity and cost are combined onto that ticker. Neither class is sold as a leaver. A held name that was halted or removed after a failure exits at the open of the first post-halt bar, or at zero when there is no such bar. While it waits for that print it is marked at zero, and leaving the index does not sell it at the last pre-halt close. Any other leaver sells at the last traded close. A rename cycle such as FISV to FI and back is one chain and does not recurse.

The seven memo fields the Agent will later replace are filled here with no LLM: equal weight `100 / rules_rank_n`, confidence 1, the ATR stop, and null target, review date, condition, and horizon. The target weight is `src/agents/ledger/sizing.py` (US-14.5). The quality factor is off.

Every run, scenario, and walk-forward fold loads enough history that the first decision date can be rankable. That is at least 252 trading days, and it is also the 260 bars the feature row requires, plus a weekday pad for exchange holidays. Decision dates still start at the window start. A scenario run starts in cash. The industry label is the 3-digit SEC SIC group in `backtests/sic_sp500.csv` ([the industry-source note](reviews/2026-09-29-rules-arm-industry-source.md), as amended by [the SIC-resolution note](reviews/2026-09-29-rules-arm-sic-resolution.md)). The label is the confirmed group for that span on that day. A member-day with no confirmed group is unrankable, alongside a missing price. Once coverage passes, the strategy run ranks without those names. Coverage-only lists them, every `to_confirm` leave and identity row, any SIC in {6770, 9995}, and the sha256 of the SIC file. It does not rank them. The live arms still use their current labels until SIC is wired there, which has to happen before `arms.enabled` is set.

## Currency and costs

Every figure is GBP.

- GBX prices and dividends are divided by 100 when the bar is loaded.
- Any other currency is converted at that day's `fx_rates` row (GBP per 1 unit). A missing rate makes the name unpriced. It is never filled at par and never filled at today's rate.
- `backtest.fx_round_trip_pct` (0.30) is a fee on top of conversion. Each non-GBP fill pays half of it, so a completed round trip costs 0.30% of notional, not 0.60%.
- Slippage defaults to `backtest.slippage_bps` (15). There is no commission.
- Bars are unadjusted, with dividend and split actions. Splits are applied to history. The dividend is credited once, in cash, on the ex-dividend date. Adjusted closes and a cash credit are not combined.
- The benchmark is `^SP500TR`, converted to GBP with the same `fx_rates`. It receives no second dividend. The point-in-time path does not substitute SPY.

## Universe, identity, and the gate

Primary membership is `index_membership` for `SP500` (`joined <= day < left`). `src/backtesting/decision.py` sets `REQUIRED_INDEXES` to `{SP500}`. A point-in-time config with no SP500 rows fails. It does not treat names that merely have a price as members.

`backtests/identity_map_sp500.csv` maps each seeded membership span to an EODHD code (`ticker`, `valid_from`, `valid_to`, `eodhd_code`, `eodhd_name`, `status`, `source`, plus the rename columns). The loader fetches `eodhd_code` only when `status` is `confirmed`, and only after the listed name matches `eodhd_name`. A `to_confirm` or missing mapping is unpriced. Vendor prices stay under `data/backtest/` and are not committed.

A member-day is rankable when the mapping is confirmed, a bar falls within `PRICE_GAP_DAYS`, and the feature row is not `insufficient_history`. A spin-off is counted as covered only when the identity row's `first_trade` date is fewer than 252 trading days before the date. The first bar in the cache is not that date. A short file for an established name stays unranked. The coverage report gives the ratio overall, for the bull, bear, and sideways windows, and for each yearly fold, and it names every unranked member with its day count. For SBNY, SIVB, and FRC it also says whether cached bars continue after 2023-03-10, stop on or before that date, or are absent. That report contains no performance figure.

`--evidence` is the only strategy command that applies the outcome table. In one process it runs the primary window, the bull, bear, and sideways scenarios, the yearly folds, and the sensitivity grid, and it passes the three measured scenario returns to the gate. `scenario_returns_pct` in a config file is rejected. The written `evidence.json` keeps the gate and the metrics for the primary run, each scenario, each fold, and each sensitivity cell. An empty scenario window or yearly fold stays in the coverage map with a null ratio, and SBNY, SIVB, and FRC must each have bars after 2023-03-10. Either gap defers before the performance tests. `--coverage-only` still does not compute a performance figure.

`backtests/leavers_sp500.csv` is every S&P 500 leave from 2012-01-01 through 2026-08-18. A row is `rename` when a same-day joiner resolved to the same CIK, `failed` on an 8-K item 1.03 within 90 days or an FDIC receivership, `acquired` on a Form 25 or 15 within 60 days after the leave and no item 1.03, or `demoted` when 10-K or 10-Q filings continue at least six months with no Form 25 or 15 in that window. The source is that filing, or the submissions record when the evidence is the CIK itself. Anything else, or two of those kinds at once, is `to_confirm`. A closed span is confirmed only when that CIK filed a 10-K whose period falls inside the span under a name matching the index company. Today's ticker list is used only for spans still open on the snapshot date. SBNY and FRC, which have no SEC record, take SIC group 602 from their FDIC BankFind pages.

`src/backtesting/decision.py` then applies the adoption-note outcome table:

- Any missing SP500 membership, coverage under 98% overall or in any scenario window or yearly fold, a missing window or fold, or failed-name bars that stop or are absent, is **defer**.
- P1–P3 failing is **no-go**: net CAGR after costs above 0, max drawdown under 30%, and at least two of the bull (2023), bear (2022), and sideways (2022-06 to 2023-06) windows positive.
- P1–P3 passing and P4 failing is **no-go-selection**. P4 compares the Rules CAGR with an exposure-matched index: each day the previous close's invested fraction times that day's GBP `^SP500TR` return, and cash at 0%, with no costs on the matched series.
- P1–P4 all passing is **go**.

The sensitivity grid is rank N 8/12/15, monthly/quarterly, and slippage 10/15/25 bps. Exit rank is 2N in every cell. The grid does not replace the three windows. Quarterly cadence replaces monthly only when both cells already pass and quarterly's CAGR is higher.

The 2026-09-26 run remains a deferral. `trading.new_buys_enabled` and `arms.enabled` stay false.

## Commands

```bash
poetry run python -m src.backtesting.main --config backtests/rules_arm.yaml --coverage-only
poetry run python -m src.backtesting.main --config backtests/rules_arm.yaml --evidence
poetry run python -m src.backtesting.main --config backtests/rules_arm.yaml --walk-forward
poetry run python -m src.backtesting.main --scenario bull
poetry run python -m src.backtesting.main --scenario bear
poetry run python -m src.backtesting.main --scenario sideways
poetry run python -m src.backtesting.main --synthetic
```

`--coverage-only` builds the coverage report and exits. It does not run the strategy. `--synthetic` is a local smoke test and is not an evidence run. A point-in-time config without SP500 membership does not download today's ticker list and does not fetch member prices from Yahoo.

Weights, the FX fee, slippage, rank N, the exit-rank multiplier, the entry cap, the hold, the stop, and the cadence are read from `config/settings.yaml`. `backtests/rules_arm.yaml` sets the window and the seed only.

## Outputs

A strategy run writes `results.json`, `trades.csv`, `equity_curve.csv`, and `run_metadata.json`. `--coverage-only` writes the coverage JSON to stdout and nothing else. The committed summary for the 2026-09-26 deferral stays `fixtures/dev/backtests/rules_arm_2026-09-26.json`. The same seed and config reproduce a rules run byte for byte; the policy is deterministic.
