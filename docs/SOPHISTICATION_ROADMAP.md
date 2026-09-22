# Sophistication Roadmap

> Public roadmap: delivered capabilities, the single active programme, and how the project will decide whether it continues.

## Overview

ZenInvest is a proof-of-concept autonomous investment agent trading a Trading 212 Practice account. Six months of live evidence (frozen fixtures in the repo) show the first design, a multi-LLM committee ruling on a random sample of ~50 tickers three times a day, had no entry edge and lost money in a rising market. The canonical repository documents that honestly and reshaped the roadmap on 2026-09-02.

**Current counts (machine-readable source in the repo):** **61 delivered · 11 pipeline · 72 total (85%)**.

## What is real (delivered)

- end-to-end pipeline: data → strategy → moderation → deterministic risk → execution → journal
- Trading 212 execution with broker-truth reconciliation, protective stops, and a BUY denial list
- deterministic risk rules with absolute veto, cost budgets with graceful degradation, kill switches
- operator dashboard, live activity feed, Slack trade commands, notifications
- agentic research tools (web, news, sector, SEC, macro) with budgets and a full audit trail
- proactive macro regime detection
- backtesting engine with paper broker and walk-forward runner
- a full decision, moderation, risk, order, and cost audit trail in SQLite
- an audited negative-result working paper with fixture-backed figures

## The one active programme: ZEN-2, the thesis-driven agent

Twelve stories replace the decision core and test it properly:

| Wave | Stories |
|------|---------|
| 1 — Close-out & foundations | Pause legacy BUYs and freeze the final measurement · deterministic full-universe ranking engine · rules-only backtest on the real universe with real-account costs (the GO / NO-GO gate) |
| 2 — Agent core | Index and Rules control arms running live alongside · LLM thesis memos for at most five names a day with a veto-only skeptic · position ledger with invalidation, target, trend-break, and review-date exits · one deliberate cycle a day |
| 3 — Experiment & consolidation | Post-mortem and lessons loop · three-arm experiment page · deletion of every replaced module |
| 4 — Decision & publication | Docs and paper refresh · six-month keep / scale / stop decision under a rule frozen before the first fill |

Governing rules: deterministic risk stays final; the LLM never sees a random sample, only the top of a ranking; no BUY without a written thesis with an invalidation level; no time-based sells inside a thesis horizon; costs are modelled as a real account; no new infrastructure; every story deletes what it replaces.

## What was closed without delivery (2026-09-08)

Evolution engine automation, conviction calibration and dynamic weights, shadow ML and offline RL, Neo4j / vector memory tracks and their curation policy, the committee-debate ablation, MLflow, parked signal ideas, and an early arXiv submission. The reasons and where each idea was absorbed are in the canonical repository's roadmap.

## Related Docs

- [Architecture](ARCHITECTURE.md)
- [Dashboard](DASHBOARD.md)
- [Honest AI-Value Review](HONEST_AI_VALUE_REVIEW.md)
- [Agentic Research](AGENTIC_RESEARCH.md)
