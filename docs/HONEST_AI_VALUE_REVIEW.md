---
title: Where LLMs Actually Add Value — An Honest Review
tags: [research, evidence, llm-value, literature-review, governance]
status: active
last_updated: 2026-09-27
related: [archive/PAPER_V2_REVIEW_AND_PLAN.md, archive/COMMITTEE_ABLATION_PLAN.md, COMPETITIVE_ANALYSIS.md, OPERATING_TARGETS.md, TRADE_LOSS_REVIEW_BASELINE.md, DECISION_QUALITY_EVALUATION.md, SOPHISTICATION_ROADMAP.md, reviews/2026-08-24-trade-loss-wave1.md]
canonical: true
---

# Where LLMs Actually Add Value: A Pre-Registered Intervention That Removed the Diagnosed Mechanism

> **Status of this document.** This is the **canonical working paper** (v2) maintained
> inside the ZenInvest repository. The shortened arXiv preprint lives at
> [`papers/arxiv/`](../papers/arxiv/) and must not drift from the substance here.
> Every statistic is generated from committed fixtures by
> `python3 scripts/paper_figures.py` → `papers/arxiv/figures/numbers.tex`. Do **not**
> regenerate figures from the live database; the extract at
> `fixtures/dev/paper/extract.json` is the freeze.
>
> **Do not submit.** US-13.2 was folded into the ZEN-2 programme on 2026-09-02:
> the arXiv decision is taken at US-14.11 after the three-arm experiment. US-11.4
> (committee ablation) was closed unmeasured at the 2026-09-08 review; the
> Rules-vs-Agent control arm replaces it as the ablation of the LLM. The
> trade-loss close-out was recorded GO on 2026-09-22. Ranking code deployed
> on 2026-09-23 is not a result in this paper. The US-14.2 rules-arm GO was
> deferred on 2026-09-26: point-in-time membership and prices did not clear
> the coverage gate, and no performance figure was taken. The next written
> gate is a three-month forward Rules-arm run after the live control arms exist.

> **Operator summary.** Pre-registered guardrails (11 Jul) drove early shallow LLM
> loss cuts from ~20+ per 30d window to **0**. Like-for-like on the repaired
> ledger, win rate 25.7% → 42.6% is not significant (Fisher *p* = 0.056); that
> comparison's two-sample MDE is **23.9 pp**, not the one-sample 8.66 pp at n=260.
> Expectancy −£6.38 → −£5.75 remained negative and was not inferentially tested.
> Big-winner hit **11.4% → 37.0% differed nominally** (Fisher *p* = 0.001).
> The −£0.65 freeze figure predates the
> 21 Jul ledger repair — do not compare it with post-repair windows. Checklist
> 4/8 on 9 Aug, 3/8 on 23 Aug. Analysis set: 278 raw outcomes → 278 realized →
> 262 unique buys → **260 decision-linked** (power-calibrated review/live floor
> 780 **not met**; live influence also requires operator sign-off).
> Committee APPROVED+CAUTION = 96.1% (n=1,659). Realized API drag 3.2%/yr on
> £8,586; strategy-family share of spend **74%**. Final legacy check 2026-09-08;
> the design is then replaced (§9).

---

## Abstract

We report a pre-registered intervention in a live multi-LLM trading deployment
that eliminated the diagnosed failure mechanism. Win rate did not significantly
improve; expectancy remained negative and was not inferentially tested; the
3-class pace mix differed. An autonomous committee — Claude strategy synthesis, GPT-4o skeptic, Gemini risk
assessor, ten deterministic veto rules — has traded on a broker practice account
since early 2026. A July investigation named early discretionary loss cuts as
the failure. Guardrails shipped 11 July 2026 drove those cuts from roughly twenty
per 30-day window to zero. Measured on a consistent ledger, 30-day win rate
moved from 25.7% to 42.6% (Fisher exact *p* = 0.056, not significant). That
two-sample comparison's MDE is 23.9 percentage points, so a 5-point win-rate
shift was never in reach. Expectancy moved from −£6.38 to −£5.75; Fisher does
not test means. Big-winner hit rose 11.4% → 37.0% (nominal Fisher *p* = 0.001). The
failure relocates to entry selection, which does not beat a coin toss (37.8% all-time win
rate versus 50%, binomial *p* = 5.4×10⁻⁵; break-even at the observed payoff is
about 57%). Trading is a hard domain because errors are expensive and
irreversible. Against 2026 surveys in which 0 of 19 primary studies reach R3
reproducibility we self-score R2, and we add a ninth claim-failure mode:
*mechanism fixed, headline outcome unresolved* — a mode we then committed ourselves, by
first reading the intervention across a data repair that made it look ninefold
worse. The conclusion is deliberately unexciting: LLMs add value in proportion to
how cheaply their errors can be caught.

---

## 1. Introduction

Between 2023 and 2026 the claim moved from "LLMs can help you work" to "LLMs can
autonomously make you money." Nowhere is the second claim made more often, or
verified less often, than in retail trading. Products and open-source frameworks
present LLM committees that research markets, debate positions, and execute
trades, frequently accompanied by large performance claims.

ZenInvest is structurally similar to these systems, which makes it a useful case
study. We built a multi-LLM adversarial committee with agentic web research,
macro regime detection, deterministic risk guardrails, full decision logging, and
autonomous execution against a real broker API in practice mode. We measured it,
froze the baselines, investigated the losses, **pre-registered a fix, shipped the
fix, watched the diagnosed mechanism go to zero — and could detect no change in
outcomes.**

Trading is the instrument, not the destination. Errors here are expensive and
irreversible: a bad fill cannot be undone by a compiler or a supervisor. That is
why a trading deployment is a stress test for *agentic authority* — who may act,
what may override them, and whether a correctly-removed failure mode is evidence
of causation. Randomized trials in coding and customer support show real LLM
value under cheap verification; they are the contrast class, not a third of this
paper.

This paper asks three questions:

1. **What does a pre-registered intervention in our own deployment actually show?** (§3)
2. **What evidence supports public claims of LLM trading profit?** (§4)
3. **Where do LLMs genuinely add value, on the strength of real evidence?** (§5–§8)

---

## 2. Relation to prior work — and what this document adds

The critique literature already exists and is strong. *The Alpha Illusion*
(arXiv 2605.16895) argues that reported alpha from end-to-end LLM trading agents
(FinCon, FinMem, TradingAgents, FinAgent, QuantAgent, FLAG-Trader) should not be
treated as deployment evidence until it survives tests for temporal integrity,
frictions, counterfactual robustness, calibration, and execution. *Profit Mirage*
(arXiv 2510.07920) demonstrates information leakage in LLM financial agents.
*TradeTrap* (arXiv 2512.02261) questions reliability and faithfulness. FINSABER
(Li et al., arXiv 2505.07078, KDD 2026) shows LLM timing strategies degrade out
of regime. Gao, Jiang & Yan (arXiv 2512.23847) provide a statistical detector
for lookahead bias and show LLM forecast skill collapses after the training cutoff.

**Reproducibility is now quantified.** Xia et al., *Agentic Trading: When LLM
Agents Meet Financial Markets* (arXiv 2605.19337), map 77 studies and code a
primary empirical subset of 19: 2/19 disclose a time-consistent split, 1/19 a
transaction-cost model, 1/19 survivorship handling, 15/19 are R0, and **0/19
reach R3**. Yao & Zheng, *Beyond Agent Architecture* (arXiv 2606.08285), audit
execution assumptions across 30 trade-relevant studies and reach the same
bottleneck from the other side: architecture reporting is clearer than the
evaluation assumptions needed to interpret a trading result. We self-score
**R2** on Xia's ladder (Table 3): public repository, pinned environment, frozen
JSON fixtures, and an end-to-end figure pipeline exist; the live broker database
and API keys do not ship, so R3 is not claimed. That is the novelty anchor —
not a new architecture.

**Closest siblings, 2026.** TradeLens (Duan et al., arXiv 2607.10286) asks whether
LLM-mediated decisions convert their induced cost into incremental profit
(*agentic viability* vs *system viability*) — the same question as our cost
hurdle, with better vocabulary. OpenPM (Cai et al., arXiv 2608.09988) is an
architectural cousin: typed constraints from natural-language mandates plus a
deterministic critic, with contamination certificates. Our delta is months of
broker-practice fills against their point-in-time simulation. NextFund (Li et al.,
arXiv 2607.11141) offers live multi-market traces with shallower audit depth:
broad-but-shallow against our deep-but-narrow.

**A 96% committee is a predicted result, not an implementation slip.**
Representational Collapse (Patel, arXiv 2604.03809) measures near-duplicate
rationales under role prompting. Emergence of Biased Consensus (Okawa, arXiv
2608.02827) shows debate can amplify shared bias, including on investment
tasks. Debate or Vote (Choi, Zhu & Li, arXiv 2508.17536) finds majority voting
accounts for most gains attributed to multi-agent debate, and that debate alone
does not improve expected correctness. Motger et al. (arXiv 2607.26212) survey
141 MAD studies and find implicit convergence on a narrow design pattern.
TrustTrade (Li et al., arXiv 2603.22567) proposes *selective* rather than
blanket consensus as a remedy. We cite these before, not after, the
pre-registered committee ablation.

**On novelty:** as a position/critique paper this would not be novel — Alpha
Illusion is that paper. As an **experience report / field note** the
contribution is a pre-registered intervention that worked mechanically and
failed economically, with committed fixtures a third party can rebuild. Realistic
venues are arXiv cs.AI or cs.MA as a field note, cross-list q-fin.TR / cs.CE, or
an agent-evaluation workshop. A top-tier statistical claim would require the
power analysis (US-11.3, §3.6).

---

## 3. First-hand evidence: the ZenInvest broker-practice deployment

### 3.1 The system under test

ZenInvest implements the architecture that LLM-trading marketing describes, with
institutional-style discipline added. Figure 0 is the authority diagram: where
model discretion ends.

![Figure 0. Authority diagram: committee proposes, deterministic code disposes.](../papers/arxiv/figures/f0_authority_diagram.png)

- **Committee:** Claude (`claude-sonnet-4-5-20250929`) synthesizes over momentum,
  mean-reversion, and factor signals; GPT-4o is the adversarial skeptic;
  Gemini 2.5 Flash is the independent risk assessor. Multi-turn debate
  (`debate_rounds: 2`); consensus aggregation is deterministic and is not an LLM.
- **Agentic research:** budgeted tool loops over live web, news, sector, SEC
  EDGAR, and macro search (20/8/7 per member, 35-call shared cap).
- **Deterministic risk:** **10** hard rules with absolute veto (`cash_floor`,
  `cautious_state`, `correlation`, `daily_loss_halt`, `drawdown`, `max_sector`,
  `max_single_stock`, `min_holding_period`, `min_positions`, `vix_limit`). No LLM
  can override. (`system_halted` is an early-return special case, not an 11th
  numbered rule.)
- **Execution:** Trading 212 Practice API; order truth reconciled against the broker.
- **Audit trail:** every strategy decision, moderation verdict, risk check,
  research call, order, and per-provider cost is persisted.
- **Learning:** shadow-only ML behind promotion gates; no model influences live
  execution. Kill switches include `debate_enabled`, the cost-degradation ladder,
  pause, and (as of 24 Aug, unmeasured) `early_wide_stop_enabled`.

The stack has run scheduled cycles on a VPS since early 2026 (project start
2026-02-22), up to three scheduled cycles per trading day. Configuration is
pinned in Appendix A.

### 3.2 Measured results

All rates carry 95% Wilson intervals.

**The pre-registered baseline and the follow-up windows sit on two different
ledgers.** The 21 July FIFO/causal-match repair rewrote historical outcome rows,
so replaying the 30 days to 11 July on the repaired ledger does not recover the
committed freeze: 70 closes at 25.7% and −£6.38 expectancy, against the frozen
71 closes at 32.4% and −£0.65. Both columns are reported below. The committed
freeze remains the confirmatory baseline — pre-registration protects against
post-hoc selection, and we do not unfreeze it — but the **like-for-like**
comparison is the replayed column against 23 August, because only those two are
measured with the same instrument.

**Table 1. Pre-registered 30-day scorecard (closed interval `[as_of−30d, as_of]`).**

| Metric | 11 Jul freeze *(pre-repair)* | 11 Jul replay *(repaired)* | 9 Aug | 23 Aug |
|--------|------------------------------|----------------------------|-------|--------|
| Closed trades | 71 | 70 | 61 | 54 |
| Win rate (95% Wilson) | 32.4% (22.7–43.9) | 25.7% (16.9–37.0) | 50.8% (38.6–62.9) | 42.6% (30.3–55.8) |
| Net PnL | −£45.95 | −£446.42 | −£64.51 | −£310.44 |
| Expectancy / trade | −£0.65 | −£6.38 | −£1.06 | −£5.75 |
| Big-winner hit | 12.7% | 11.4% | 37.7% | 37.0% |
| Big-loser rate | 62.0% | 68.6% | 45.9% | 55.6% |
| Early shallow LLM cuts | ~20+ | 13 | **0** | **0** |
| Checklist vs freeze | — | — | **4/8** | **3/8** |

Read across the pre-repair freeze and 23 August, expectancy appears to worsen
roughly ninefold. Read like-for-like on the repaired ledger, **win rate did not
significantly improve and expectancy remained negative**: win rate 25.7% → 42.6% (Fisher exact
two-sided *p* = 0.056; two-sample MDE **23.9 pp** at n=70 vs 54). Expectancy
−£6.38 → −£5.75 is a mean, not a Fisher test. **Pace labels differ descriptively:**
big-winner hit 11.4% → 37.0% (8/70 vs 20/54, nominal Fisher *p* = 0.001); big-loser
68.6% → 55.6% (p = 0.19). The honest statement is therefore not that the
intervention made outcomes worse, and not that nothing changed. It is that
**the diagnosed mechanism went to zero, headline win rate / expectancy did not
move detectably, and the winner mix did.** §3.6 bounds what "not detectable"
is worth here.

The apparent ninefold deterioration is an artifact of comparing across a data
repair. That is failure mode 6 in our own taxonomy, committed by us, and it is
the reason Table 1 carries four columns instead of three.

90-day window at the freeze date: 152 closed trades, expectancy −£0.53/trade.
Figure 5 plots the slope. Figure 1 is the interrupted time series, drawn entirely
on the repaired ledger: the mechanism in the lower panel goes to zero, and the
expectancy series above it neither improves nor deteriorates — it stays in the
−£5 to −£9 band it has occupied since May.

![Figure 1. Interrupted 30-day expectancy. Mechanism to zero; outcome did not follow.](../papers/arxiv/figures/f1_interrupted_expectancy.png)

![Figure 5. Like-for-like scorecard on the repaired ledger.](../papers/arxiv/figures/f5_preregistered_scorecard.png)

**Table 2. Denominator and exclusion flow (as of 2026-08-23).**

These are three different units. They are not a growth series.

| Stage | n | Dropped | Reason |
|-------|---|---------|--------|
| Raw `trade_outcomes` rows (`sell_timestamp` ≤ as-of) | 278 | — | — |
| Realized (buy and sell `status=filled`) | 278 | 0 | unfilled linked orders |
| Unique closed buys (`distinct buy_order_id`) | 262 | 16 | partial / multiple exits |
| Decision-linked (±1 h BUY or QUEUED on a live cycle) | **260** | 2 | no causal strategy decision |
| Analysis-set win rate | 92/260 = 35.4% | | unique buy with causal decision |

**Gates (state which, on what denominator):**

| Gate | Threshold | Denominator | n | Met? |
|------|-----------|-------------|---|------|
| Influence-review | 780 | independent decision-linked unique buys | 260 | **no** |
| Unique-buys count | — | distinct filled `buy_order_id` | 262 | not a gate |
| Live ML | 780 + sign-off | independent decision-linked unique buys | 260 | **no** (`live_influence` never auto-passes) |

A 21 Jul replay of the same flow is 215 / 215 / 199 / 197, versus the v1 write-up
of 214 / 198 / 196 (off by +1 at each step).

Moderation derivation (D4). Last non-null `moderation_logs.consensus` per
`(cycle_id, ticker)` with `timestamp ≤ as_of`:

```text
n = 1,659
APPROVED 1,064 | CAUTION 531 | BLOCKED 64
APPROVED + CAUTION = 96.1%   (CAUTION still executes, at a size haircut)
APPROVED-only = 64.1%
BLOCKED = 3.9%
```

Realized unique buys joined to the nearest consensus on the same ticker within
±6 hours: APPROVED 187 (35.3% wins, −£1,425); CAUTION 73 (35.6%, −£261);
BLOCKED 2 (1 win, +£65). CAUTION is indistinguishable from APPROVED on this
join. The BLOCKED cell is n=2 — we do **not** repeat a "3/3 BLOCKED were
losers" claim; the live join does not support it. Exploratory until the
pre-registered ablation.

### 3.3 Loss attribution: the finding, then the timeline

**(a) The pre-registered intervention worked mechanically.** The July
investigation found an engineered asymmetry: profit-taking blocked below +10%,
discretionary loss exits allowed at any loss after 1–10 days, and the strategy
LLM front-running the 12-day stagnation and 10-day slow-bleed rules. Guardrails
shipped 11 July 2026. Early shallow LLM loss cuts went from ~20+ per 30-day
window to **zero** and stayed at zero through 23 August. That is a successful
removal of the diagnosed mechanism.

**(b) Headline win rate did not significantly improve and expectancy remained
negative, so the mechanism was not shown to be the cause of those losses.**
Like-for-like on the repaired ledger (§3.2), win rate rose 25.7% → 42.6% at
Fisher *p* = 0.056 (not significant; two-sample MDE **23.9 pp**). Expectancy
−£6.38 → −£5.75 is a mean — Fisher does not apply. Big-winner hit **did**
change nominally: 11.4% → 37.0%, Fisher *p* = 0.001. The 8.66 pp one-sample figure is
the n=260 gate calibration, not this 70-vs-54 test. Win rate rose without
producing positive expectancy because losers remain larger than winners — the
exit channels in (c) are where that happens. The paper's v1 headline — "early
discretionary exits were the strongest observed failure mechanism" — is
therefore unsupported as a *causal* claim for expectancy, even though it was a
correct *description* of July behaviour. We do not claim the reverse either:
observed expectancy remained negative after removing the mechanism.

**(c) Re-ranked mechanisms (30 days to 23 Aug; Figure 4).** None of these are
randomized.

1. Unattributed broker −12% stops — 8 fills, −£287, short holds, 0 wins in the window.
2. Deterministic slow-bleed at ~10 days — 17/17 losers, −£259, firing just before
   the ≥12-day winner zone.
3. Unlabelled LLM `hard_exit` after −8%/24h — 4 fills, −£125.
4. Gain realization is the only positive named channel: +£360, n=23.

![Figure 4. Exit-channel waterfall, 30 days to 23 Aug.](../papers/arxiv/figures/f4_exit_channel_waterfall.png)

Hold time is associated, large, and **not monotone** (Figure 2). Positions held
≥12 days: 65.3% wins (49/75, +£560). Positions held <12 days: 27.6% (56/203,
−£2,173). Fisher OR 4.95, *p* = 1.4×10⁻⁸, n=278 realized rows. The 8–12 day
bucket is a trough (16.9%, n=65) — slow-bleed, not a reason to "just hold
longer." Survivor bias: names that can be held 12 days are not a random subset.

![Figure 2. Hold-time outcome curve.](../papers/arxiv/figures/f2_hold_time.png)

**(d) Entry selection does not beat a coin toss (Figure 3).** This is the
strongest result in the project. All-time realized closes: 105/278 = 37.8%
(Wilson 32.3–43.6%) versus 50%, binomial *p* = 5.4×10⁻⁵. Break-even at the
observed payoff is ~57%. Post-guardrail sells on or after 12 July: 39/90 = 43.3%
(Wilson 33.6–53.6%), not distinguishable from 50% (*p* = 0.25). Observational:
there is no randomized control arm.

![Figure 3. Entry quality versus a coin toss.](../papers/arxiv/figures/f3_entry_vs_coin_toss.png)

**(e) Costs: realized versus projected (Figure 7).** Settled `cost_logs` from
3 March to 23 August 2026: £129.73 over 174 days, annualized **£272**. Capital
at 23 Aug: £8,586. Realized API drag: **3.2%/year**. Strategy-family purposes
(`strategy`, `strategy_candidates`, `strategy_positions`) are **74%** of spend
— not the 84% figure from a May planning document, which was never a committed
measurement. The v1 "7–9%/year on ~£10k" combined a £500–750/year *projection*
with a 1–2% spread *projection*. Spread drag remains a projection and is not in
Figure 7. TradeLens's vocabulary is the right one: this is a question of
*agentic viability* (does intelligence convert into incremental profit?) sitting
on top of *system viability* (can the book clear its own cost at this capital?).
At £272/year the 1% of-capital line is crossed near £30k; the v1 projection
crossed it nearer £100k.

![Figure 7. Realized API cost as a share of capital.](../papers/arxiv/figures/f7_cost_hurdle.png)

**(f) The committee is a priced filter that filters ~4% (Figure 6).** See the
derivation in §3.2. CAUTION ≈ APPROVED on realized unique buys. The collapse
and debate literature in §2 is the prior: a 96% approval rate is what those
papers predict when role-prompted agents occupy a narrow cone and debate is
mostly voting. Whether the multi-LLM debate earns its moderation cost is a
pre-registered open question (US-11.4), labelled **exploratory** until that
ablation ships.

![Figure 6. Committee funnel.](../papers/arxiv/figures/f6_committee_funnel.png)

### 3.4 What the deployment did well

Honesty cuts both ways.

- **Safety engineering worked.** Zero unintended live-capital exposure;
  deterministic vetoes, cost-degradation ladder, and broker-truth reconciliation
  functioned under months of unattended Practice operation.
- **The system is diagnosable.** The exit-asymmetry bug was found from the
  system's own logs in days, with a frozen baseline and a falsifiable date.
- **The pre-registration survived contact with a disappointing result.** We
  shipped the fix we said we would ship, measured the window we said we would
  measure, and are publishing that the economic prediction was wrong. That is
  the meta-finding.
- **Cost control worked.** Multi-LLM operation stayed inside £2/£1/£1 daily
  provider budgets and a £60 monthly cap.
- **The dataset is the asset.** 260 decision-linked unique buys, with moderation
  telemetry, research logs, and benchmark-relative alpha, suitable for further
  analysis, still small and observational.

### 3.5 Limitations of our evidence

- **Practice account.** No real fills, slippage, or market impact.
- **Small sample, and the win-rate null is bounded but weak.** The two-sample
  MDE for the 70-vs-54 like-for-like win-rate comparison is **23.9 pp**. The
  one-sample 8.66 pp figure is the n=260 `big_loser_rate` gate calibration — do
  not attach it to Table 1. We can support "no evidence of a large win-rate
  shift"; we cannot exclude a 5 pp effect.
- **The intervention was not randomized.** August market conditions differ from
  July; guardrail, prompt, and drift overlap.
- **Hold-time association carries survivor bias**; the 8–12 day trough shows
  "hold longer" is not a monotone remedy.
- **Single deployment, single period, one configuration lineage.** No
  counterfactual control arm. Regime-stratified figures wait on power (US-11.2).
- **Ledger repair.** Historical as-of windows must be closed intervals. Open-ended
  `sell_timestamp >= cutoff` queries leak later trades into a historical as-of.
  The 11 Jul freeze cannot be reconstructed from the repaired ledger, so the
  confirmatory baseline and every follow-up window are measured with different
  instruments. Table 1 reports both columns for this reason.

### 3.6 What this sample can and cannot detect (US-11.3)

Power calibration ships in `src/learning/evaluation/power.py`
(`poetry run python -m src.learning.cli power-calibration`). At α = 0.05,
80% power, and the calibration prior *p* = 0.54 for `big_loser_rate`:

| Sample | Minimum detectable effect |
|--------|---------------------------|
| n = 200 (former conventional review floor) | **9.87 pp** |
| n = 260 (our decision-linked analysis set) | **8.66 pp** |
| n = 780 | 5.00 pp (the pre-registered target) |

Two consequences, and the paper commits to both.

**The old influence-review gate was met on count, not on power.** The 260
decision-linked entries cleared the former conventional threshold of 200. To
detect the 5-point improvement the gate exists to authorise, the sample needs
**780**; US-11.3 therefore raised both review and live floors to 780. Table 2
reports the current policy, which this sample does not meet.

**Our null is real but weak, and it is not uniform.** "No detectable win-rate
change after the intervention" and "no change" are different claims. The
like-for-like win-rate comparison is n=70 vs n=54; its two-sample MDE is
**23.9 pp**, so a 5-point shift was never in reach. The 8.66 pp figure is the
one-sample `big_loser_rate` MDE at n=260 (gate calibration), not the Table 1
test. Separately, big-winner hit **differed nominally** (11.4% → 37.0%, Fisher
*p* = 0.001); the observational comparison is not causal. The honest reading
of §3.2 is that win rate showed no detectable improvement at this sample size
and expectancy stayed negative without a mean test — not that every cell was
a null.

This is the discipline checklist item 3 asks of everyone else, applied here.

---

## 4. The LLM-trading evidence landscape

Targeted evidence review, not systematic. We prioritized forward-only or live
evaluations, studies that audit temporal leakage and frictions, and primary
regulatory sources. Citations in the 2026-08-24 revision were checked against arXiv abstract
pages. A 2026-09-25 addendum adds Look-Ahead-Bench in §4.2 and the
practitioner research-use notes in §7. That addendum did not repeat the
24 August pass. “Audited live alpha” means positive net performance
over a disclosed forward period, with costs, execution rules, and an inspectable
record. Absence from this review is not proof that no contrary evidence exists.

### 4.1 Live benchmarks show inconsistent results

- **Alpha Arena Season 1** (nof1.ai, Oct–Nov 2025): six frontier models traded
  $10,000 each of real capital in live crypto perpetuals. Four of six finished
  negative; the organizers' diagnosis was cost-dominated overtrading. Season 1.5
  and the announced Season 2 (web search, longer thinking, multi-step execution)
  are the natural forward tests of the claims in this paper; they do not yet
  change them.
- **TradeRank Arena** (2026): 44 models, 6 completed seasons, 2,527 trades.
  42.6% of model-seasons finished profitable; rankings reshuffle. This does not
  establish a no-edge base rate because payoffs and observations are not
  independent.
- **DeepFund** (arXiv 2503.18313): live arena on post-training-cutoff data; no
  consistent professional-grade fund-management capability.

### 4.2 Backtests face material contamination risk

MarketSenseAI 2.0's 125.9% (vs 73.5% index) is a backtest. Gao et al. (arXiv
2512.23847) show LLM forecast skill concentrates on firm-dates the model
plausibly memorized and collapses after the training cutoff. Profit Mirage and
Alpha Illusion generalize: reported Sharpe ratios from FinMem/FinCon/TradingAgents-class
systems cannot be distinguished from contamination, friction omission,
short-sample noise, and narrative fitting. Xia et al. and Yao & Zheng (see §2)
quantify how rare a time-consistent, costed, R3-grade evaluation still is.

Two later checks say the same thing in numbers. Li et al. (FINSABER, arXiv
2505.07078) extend the horizon to about two decades and a wider universe:
buy-and-hold ranks with or above the LLM agents, and neither FinMem nor
FinAgent shows statistically detectable alpha. Look-Ahead-Bench (arXiv
2601.13770) splits a return test into an earlier window and a later one.
Ordinary models post large earlier alpha and then lose about 15 to 22
percentage points of it; buy-and-hold does not decay. A model that only knew
information available at the time does not show that collapse.

### 4.3 Regulators have acted against misleading AI claims

The CFTC maintains a customer advisory titled *“AI Won't Turn Trading Bots into
Money Machines.”* The FTC's Operation AI Comply targeted deceptive AI earnings
claims; 2024 FTC data report $12.5B in total US fraud losses, including $5.7B
attributed to investment scams. The SEC has settled cases involving false or
misleading claims about advisers' use of AI. Open-source "vibe trading"
frameworks, read carefully, label their numbers *illustrative*.

### 4.4 Verdict

We found no public example meeting our stated standard for sustained, audited,
live LLM trading alpha. Existing results mix backtests, short live windows, and
simulations under incompatible protocols. Our deployment adds one transparent
negative case with a falsified mechanism; it does not estimate the population
performance of LLM traders.

---

## 5. Why trading is a hard domain

Randomized and quasi-experimental evidence outside trading is real, and it
explains *why this domain is different* rather than competing for space with
§3.

Copilot's greenfield RCT (Peng et al., arXiv 2302.06590) found 55.8% faster
completion (95% CI 21–89%) on a well-specified HTTP-server task. METR's
randomized trial (arXiv 2507.09089) found experienced open-source maintainers
19% *slower* with early-2025 AI tools while believing they were 20% faster —
self-report is not measurement. Brynjolfsson, Li & Raymond (NBER w31161) found
a generative-AI support assistant raised issues-resolved-per-hour 14% on
average and 34% for novices, with no loss of customer satisfaction. The 2026
Alibaba field experiment (Zhu et al., arXiv 2605.14830) nuances that picture:
agentic deployment shortened chats but **lowered ratings** on AI-eligible
conversations, and human intervention after an emotional escalation did not
reliably restore quality. Enterprise surveys in 2026 report high cancellation
rates for agentic projects and a minority of organisations with any agent in
production; we treat those as framing, not as our measurement.

The discriminator is verification cost. Support and greenfield coding have cheap
error correction (a supervisor, a test suite, a compiler). Trading fills are
irreversible, costed, and scored by a market that does not care about the
rationale. That is why a 96% committee and a coin-toss entry rate can coexist
with a well-engineered audit trail.

---

## 6. A taxonomy of claim failure modes

| # | Failure mode | Mechanism | Canonical example |
|---|--------------|-----------|-------------------|
| 1 | **Backtest contamination** | Model memorized the outcome period; frictions omitted | LLM trading backtests (arXiv 2512.23847) |
| 2 | **Short-window luck** | Small n, trending market, survivor amplification | Alpha Arena winners' two-week returns |
| 3 | **Perception–reality gap** | Users *feel* faster/better; measurement disagrees | METR: −19% actual vs +20% perceived |
| 4 | **Simulation quoted as result** | "Illustrative" dashboards circulate as track records | Vibe-trading marketing halo |
| 5 | **Aggregate masking** | Averages hide regime/segment failure | A policy profitable in RISK_ON only |
| 6 | **Cost-blind accounting** | Gross gains quoted; API, review, and error costs excluded | Projected 7–9%/yr hurdle quoted as if measured |
| 7 | **AI washing / fraud** | No AI, or no trading, behind the claim | FTC/CFTC/SEC docket |
| 8 | **Autonomy overreach** | Errors become costly when actions lack independent checks | July early discretionary exits |
| 9 | **Mechanism fixed, headline outcome unresolved** | A correctly-diagnosed and successfully-removed failure mode is treated as evidence of causation | This paper: shallow cuts → 0, expectancy remained negative and was not inferentially tested; big-winner hit 11.4% → 37.0% (nominal *p* = 0.001) |

Mode 9 is the one this deployment demonstrated first-hand. It is the reason v1
had to be rewritten rather than patched.

---

## 7. Where LLMs genuinely add value — recommendations

The evidence supports a simple discriminator: **LLMs add value in proportion to
how cheaply their errors can be caught, and destroy value in proportion to how
much autonomous authority they hold over irreversible outcomes.**

**Strong evidence of value (adopt):** novice uplift in supported workflows;
drafting, summarization, and synthesis under human review (this paper is an
instance); structured extraction checkable by schema, tests, or reconciliation;
research augmentation with citations surfaced; conversational operations over
audited, confirm-gated actions.

**How investment firms use that, as of 2026-09-25.** The public accounts are
about research speed, and they do not report a return. Balyasny describes
research agents used by about 95% of its investment teams: a central-bank
review that took about two days can take about 30 minutes, and a person
reviews the artifact. Janus Henderson's LIBROS project is a research desk
that gathers internal and external notes so analysts spend time on the
judgment. Robeco already runs machine-learning signals on text and numbers;
a GPT-style earnings forecast looked promising and then added nothing once
it was compared with those signals. They kept generative tools for speeding
up research, including a first pass at replicating a published idea, with a
researcher still checking the result. None of these accounts is a substitute
for the three-arm test in §9.

**Weak or negative evidence (avoid, or gate hard):** LLMs as a trading
information edge; unsupervised long-horizon autonomy over irreversible actions;
expert-workflow substitution in deeply familiar contexts; unverified generation
in high-stakes domains.

**Design translation:** keep risk deterministic; make every LLM authority
kill-switchable; freeze baselines before interventions; treat the audit trail as
the product; do not promote shadow learning onto the live path; do not treat a
removed mechanism as a cause. Below roughly £30k of capital, realized API spend
alone is a material drag; the architecture cannot clear even its *measured*
intelligence cost independently of skill. Spread remains extra.

---

## 8. A checklist for evaluating any "AI makes money / saves X%" claim

1. Is the number from a **live forward test** or a backtest? If backtest: does
   the evaluation window postdate the model's training cutoff?
2. Is it **net of all costs** (API, infrastructure, human review, error correction)?
3. What is **n**, and what effect size could that n actually detect?
4. Is performance **stratified** (by regime, user skill, task type), or an aggregate?
5. Is it **measured** or self-reported?
6. Who **audits** the number — and does the claimant survive the FTC/SEC standard
   they would be held to if the claim were in a prospectus?
7. Is there a **control arm** — what would the baseline have achieved?
8. Would the claimant **publish a negative result?** (This repository does.)
9. If a mechanism was removed and the outcome did not follow, was the causal
   claim **withdrawn?** (Mode 9. This revision is our answer.)

---

## 9. Publication path for this work

- **Now:** v2 working paper in this repository and the public mirror; figures
  rebuild from committed fixtures; LaTeX synced. Not a submission.
- **2026-09-08:** final Wave 1 check and legacy close-out
  ([reviews/2026-09-08-wave1-check-and-legacy-closeout.md](reviews/2026-09-08-wave1-check-and-legacy-closeout.md)).
  The last data point for the batch-classifier design; autonomous BUYs are paused
  from that date.
- **US-11.3 shipped 2026-08-24** (§3.6): the power calibration that turns "no
  evidence of edge" into a minimum-detectable-effect statement.
- **US-11.4 closed unmeasured.** The committee is being removed, so the
  pre-registered debate ablation can no longer be run. Its question, "does the LLM
  earn its cost?", is answered more directly by the ZEN-2 three-arm experiment:
  an Index arm, a Rules arm (same universe, sizing, exits, no LLM), and an Agent
  arm (rules shortlist + LLM thesis memos), all net of real-account costs, under a
  decision rule frozen before the first fill. Design and acceptance criteria:
  [SOPHISTICATION_ROADMAP.md](SOPHISTICATION_ROADMAP.md); diagnosis:
  [AGENT_EFFECTIVENESS_REVIEW.md](AGENT_EFFECTIVENESS_REVIEW.md).
- **US-14.10:** add §3.7 "Thesis-driven redesign and three-arm experiment" with
  fixture-backed numbers; sync `papers/arxiv`.
- **US-14.11 (six months after Agent v2 go-live):** the keep / scale / stop
  decision, written up either way. Only then decide arXiv (primary **cs.AI** or
  cs.MA, cross-list q-fin.TR and cs.CE). A double-blind variant (WP8) is not in
  this revision.

Claims stay scoped to what n supports: *an audited negative case study, a
falsified mechanism, observed residual failure modes, a pre-registered redesign
with control arms, and the conditions under which related evidence finds LLM
value.*

## 10. Conclusion

We found the bug, pre-registered a fix, shipped it, drove the bug to zero, and
the system got worse. The mechanism was not the cause. Entry selection does not
beat a coin toss. A priced multi-LLM filter that approves 96% of proposals is
doing what the 2026 debate literature says committees do. Realized API spend is
3.2%/year of current capital, 74% of it on the strategy family; that is a
viability question, not a rounding error.

The conclusion is deliberately unexciting. LLMs are useful in bounded workflows
where errors are cheap to detect. The reviewed evidence does not establish them
as a trading information edge or as reliable autonomous decision makers without
independent checks. A correctly-removed failure mode is not a cause. Publish
that.

---

## Appendix A. Configuration (pinned 2026-08-23)

Study-period pins below. Live VPS pins moved on 2026-08-25 to
`claude-sonnet-5` / `gpt-5.6-terra` / `gemini-3.5-flash-lite` (see
`config/settings.yaml`); this appendix is not rewritten.

| Item | Value |
|------|--------|
| Strategy model | `claude-sonnet-4-5-20250929` |
| Moderator 1 | `gpt-4o` |
| Moderator 2 | `gemini-2.5-flash` |
| Debate rounds | 2 (opening + one rebuttal) |
| Research caps | 20 / 8 / 7 (strategy / skeptic / risk), shared ceiling 35 |
| Daily provider budgets | £2 / £1 / £1 (Anthropic / OpenAI / Google) |
| Monthly cap | £60 |
| Risk rules | 10, listed in §3.1 |
| Shadow ML | off the live path; promotion gates never auto-pass |

---

## Table 3. R-ladder self-assessment

Rubric: Xia et al., arXiv 2605.19337 (primary n=19: 15/19 R0, 0/19 R3). Yao &
Zheng, arXiv 2606.08285, is the execution-assumption sibling (30 studies), not
the source of the 0/19 R3 count.

| Criterion | Self-score | Evidence |
|-----------|------------|----------|
| Runnable code | pass | Public repository, `poetry.lock` |
| Pinned models / config | pass | Appendix A; `config/settings.yaml` |
| Frozen evaluation windows | pass | `fixtures/dev/trade_loss_review_*.json` |
| Figure/table pipeline | pass | `scripts/paper_figures.py` from fixtures only |
| Live DB / API keys / fill snapshots | fail | gitignored; not in the package |
| **Overall** | **R2** | Runnable with gaps. R3 is not claimed. |

---

## References

**ZenInvest first-hand evidence (reproducible in-repo)**

- Figure/table freeze: `fixtures/dev/paper/extract.json`;
  `python3 scripts/paper_figures.py`
- 11 Jul confirmatory freeze: `fixtures/dev/trade_loss_review_baseline_2026-07-11.json`
- 23 Aug review: `fixtures/dev/trade_loss_review_2026-08-24.json`;
  [reviews/2026-08-24-trade-loss-wave1.md](reviews/2026-08-24-trade-loss-wave1.md)
- Procedure: [TRADE_LOSS_REVIEW_BASELINE.md](TRADE_LOSS_REVIEW_BASELINE.md)
- Verification gates: `src/learning/evaluation/gates.py`;
  [DECISION_QUALITY_EVALUATION.md](DECISION_QUALITY_EVALUATION.md)

**Live LLM-trading experiments**

- Alpha Arena (nof1.ai): https://nof1.ai/
- TradeRank Arena: https://www.traderank.ai/llm-trading-benchmark
- DeepFund: https://arxiv.org/abs/2503.18313

**LLM-trading critique, contamination, reproducibility**

- The Alpha Illusion: https://arxiv.org/abs/2605.16895
- Profit Mirage: https://arxiv.org/abs/2510.07920
- TradeTrap: https://arxiv.org/abs/2512.02261
- FINSABER (KDD 2026): https://arxiv.org/abs/2505.07078
- Look-Ahead-Bench: https://arxiv.org/abs/2601.13770
- Gao, Jiang & Yan, lookahead: https://arxiv.org/abs/2512.23847
- Glasserman & Lin: https://arxiv.org/abs/2309.17322
- Xia et al., Agentic Trading / R-ladder: https://arxiv.org/abs/2605.19337
- Yao & Zheng, Beyond Agent Architecture: https://arxiv.org/abs/2606.08285
- TradeLens: https://arxiv.org/abs/2607.10286
- OpenPM: https://arxiv.org/abs/2608.09988
- NextFund: https://arxiv.org/abs/2607.11141
- TrustTrade: https://arxiv.org/abs/2603.22567
- MarketSenseAI 2.0 (backtest, for contrast): https://arxiv.org/abs/2502.00415

**Practitioner research use (time saved; no published return)**

- Balyasny research agents: https://openai.com/index/balyasny-asset-management/
- Janus Henderson LIBROS: https://www.nasdaq.com/press-release/janus-henderson-and-general-catalysts-percepta-build-ai-native-investment-and-client
- Robeco, in the 2026 active-management note: https://assets.contentstack.io/v3/assets/blt9415ea4cc4157833/blt1ca9b02ee23c99d4/AI-in-Active-Fund-Management-2026.pdf

**Multi-agent debate and consensus**

- Representational Collapse: https://arxiv.org/abs/2604.03809
- Emergence of Biased Consensus: https://arxiv.org/abs/2608.02827
- Debate or Vote: https://arxiv.org/abs/2508.17536
- Motger et al., MAD survey: https://arxiv.org/abs/2607.26212

**Regulatory and fraud record**

- CFTC: https://www.cftc.gov/LearnAndProtect/AdvisoriesAndArticles/AITradingBots.html
- FTC, Operation AI Comply: https://www.ftc.gov/news-events/news/press-releases/2024/09/ftc-announces-crackdown-deceptive-ai-claims-schemes
- FTC, 2024 fraud losses: https://www.ftc.gov/news-events/news/press-releases/2025/03/new-ftc-data-show-big-jump-reported-losses-fraud-125-billion-2024
- SEC AI-washing: https://www.sec.gov/newsroom/press-releases/2024-36

**Cross-domain LLM value evidence**

- Peng et al., Copilot RCT: https://arxiv.org/abs/2302.06590
- METR RCT: https://arxiv.org/abs/2507.09089
- Brynjolfsson, Li & Raymond, NBER w31161: https://www.nber.org/papers/w31161
- Zhu et al., Alibaba HITL: https://arxiv.org/abs/2605.14830
- Agentic ROI position: https://arxiv.org/abs/2505.17767

**Vibe-trading landscape (claims reviewed)**

- HKUDS/Vibe-Trading: https://github.com/HKUDS/Vibe-Trading
- virattt/ai-hedge-fund: https://github.com/virattt/ai-hedge-fund
