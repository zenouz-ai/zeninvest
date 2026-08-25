# Paper figure extract (US-13.2)

Sanitized aggregates used by `scripts/paper_figures.py` to rebuild F0–F7 and
`papers/arxiv/figures/numbers.tex` from a **fresh checkout** with no live
database.

**Freeze:** 2026-08-23 23:59:59 UTC. Do not regenerate this file from live
`data/investment_agent.db` at figure-render time. If the live ledger is
re-audited, bump `as_of`, rewrite this extract, and re-run the figure script.

**What is in here:** counts, rates, PnL, costs, committee consensus, hold-time
buckets, 30-day rolling expectancy. No tickers, order ids, prompts, or
positions.

**What is not in here:** the pre-registered 11 Jul freeze
(`../trade_loss_review_baseline_2026-07-11.json`) and the 23 Aug review
(`../trade_loss_review_2026-08-24.json`). Those remain the confirmatory
scorecard sources. This extract adds T2, F1/F2/F6/F7, the 9 Aug checklist
column, and the realized cost split.

**Reconstruction note.** Replaying a 30-day window ending 2026-07-11 on the
post-repair ledger does **not** recover the committed freeze (71 closes,
32.4% win rate). The 21 Jul FIFO/causal-match repair rewrote historical
outcome rows. Table 1 therefore carries **both** columns: the committed freeze
(confirmatory, pre-registration) and the repaired-ledger replay (like-for-like
with 9 Aug / 23 Aug). Interval is `[as_of−30d, as_of]` with
`as_of = 2026-07-11T23:59:59` — not calendar `2026-06-11 00:00`. Verified
2026-08-25 on the live ledger: 70 closes, 18 wins (25.7%), −£446.42, −£6.38,
big-winner 11.4% (8/70), big-loser 68.6% (48/70), 13 shallow cuts. Do not mix
the pre-repair freeze with a post-repair window.
