---
title: Where LLMs Actually Add Value — An Honest Review
tags: [research, evidence, llm-value, literature-review, governance]
status: active
last_updated: 2026-07-21
related: [COMPETITIVE_ANALYSIS.md, OPERATING_TARGETS.md, TRADE_LOSS_REVIEW_BASELINE.md, DECISION_QUALITY_EVALUATION.md, SOPHISTICATION_ROADMAP.md]
canonical: true
---

# Where LLMs Actually Add Value: An Audited Field Note from an Autonomous Multi-LLM Trading Deployment

> **Status of this document.** This is the **canonical working paper** maintained inside
> the ZenInvest repository. The shortened arXiv preprint lives at
> [`papers/arxiv/`](../papers/arxiv/) and must not drift from the substance here.
> It combines (a) first-hand evidence from ZenInvest's broker-practice multi-LLM trading
> deployment on the Trading 212 Practice API with (b) a literature review of public
> claims that LLMs generate significant economic value — in trading and in other
> domains — and (c) recommendations on where LLMs genuinely earn their cost. Every
> ZenInvest number cited here is reproducible from
> `fixtures/dev/trade_loss_review_baseline_2026-07-11.json`,
> `fixtures/dev/baseline_v6_north_star.json`, and the procedures in
> [TRADE_LOSS_REVIEW_BASELINE.md](TRADE_LOSS_REVIEW_BASELINE.md).

> **Operator summary.** Over the 30-day window frozen 2026-07-11, ZenInvest closed 71
> Practice trades at 32.4% win rate and −£0.65 expectancy; 90-day expectancy was
> −£0.53. As of 2026-07-21 (interim, pre–2026-08-08 review): rolling 30d expectancy
> −£8.06 and checklist 1/8 vs freeze. The integrity-rebuilt database contains **214**
> outcome rows, **198** unique closed buy orders, and **196** independent,
> decision-linked entries eligible for the learning gate. Strongest
> observed failure mechanism: early strategy-LLM exits; cost hurdle ~7–9%/year
> on ~£10k. Keep risk deterministic; gate arXiv (US-13.2) on the formal Aug-8 review
> and VER-1 (US-11.3/11.4).

---

## Abstract

Commercial products and academic papers increasingly claim that large language models
(LLMs) can autonomously generate trading profits and deliver large productivity gains
across knowledge work. We examine these claims from two directions. First, we report
first-hand evidence from ZenInvest, an autonomous multi-LLM trading system (Claude
strategy synthesis, GPT-4o skeptic, Gemini risk assessor, deterministic Python risk
veto) that has traded continuously on a Trading 212 practice account since early 2026
with a complete decision-level audit trail. Over the 30-day window frozen on
2026-07-11 the system closed 71 trades with a 32.4% win rate, −£45.95 net PnL, and
−£0.65 expectancy per trade; over 90 days (same freeze), 152 closed trades with
−£0.53 expectancy. An interim post-guardrail re-measure as of 2026-07-21 is
reported in §3.2; rolling 30-day expectancy remained
negative and had not yet improved versus the freeze. The strongest observed failure
mechanism was the strategy
LLM's *discretionary impatience* — front-running deterministic hold-time discipline
with early loss realizations — compounded by an exit-policy asymmetry and a cost
hurdle (LLM fees plus spreads ≈ 7–9%/year on small capital). Second, we review selected
public evidence: live benchmarks show inconsistent results across models and seasons;
several studies identify lookahead bias and omitted frictions in LLM trading backtests;
and regulators have acted against misleading AI claims.
We then contrast domains where randomized and quasi-experimental evidence shows real
LLM value — customer support (+14% productivity, +34% for novices), constrained code
generation, drafting and summarization under human review — against domains where
measured value is negative or unproven, including a randomized trial in which
experienced developers were 19% *slower* with AI assistance while believing they were
20% faster. We propose a taxonomy of claim failure modes and a practical checklist for
evaluating AI value claims. Our conclusion is deliberately unexciting: LLMs are
useful in bounded workflows where errors are cheap to detect, but the reviewed evidence
does not establish them as a trading information edge or as reliable autonomous
decision makers without independent checks.

---

## 1. Introduction

Between 2023 and 2026 the claim moved from "LLMs can help you work" to "LLMs can
autonomously make you money." Nowhere is the second claim made more often, or verified
less often, than in retail trading. Products and open-source frameworks — "vibe
trading" agents, AI hedge-fund clones, autonomous crypto bots — present LLM committees
that research markets, debate positions, and execute trades, frequently accompanied by
large performance claims.

ZenInvest is structurally similar to these systems, which makes it a useful case study.
We built a multi-LLM
adversarial committee with agentic web research, macro regime detection, deterministic
risk guardrails, full decision logging, and autonomous execution against a real broker
API in practice mode. We measured it, froze the baselines, investigated the losses,
and compared the result with selected public evidence.

This paper asks three questions:

1. **What does our own deployment actually show?** (§3)
2. **What evidence supports public claims of LLM trading profit?** (§4)
3. **Where do LLMs genuinely add value, on the strength of real evidence?** (§5–§7)

## 2. Relation to prior work — and what this document adds

The critique literature already exists and is strong. *The Alpha Illusion* (arXiv
2605.16895) argues that reported alpha from end-to-end LLM trading agents (FinCon,
FinMem, TradingAgents, FinAgent, QuantAgent, FLAG-Trader) should not be treated as
deployment evidence until it survives tests for temporal integrity, frictions,
counterfactual robustness, calibration, and execution. *Profit Mirage* (arXiv
2510.07920) demonstrates information leakage in LLM financial agents. *TradeTrap*
(arXiv 2512.02261) questions the reliability and faithfulness of LLM trading agents.
FINSABER (Li et al., "Can LLM-based Financial Investing Strategies Outperform the
Market in Long Run?", arXiv 2505.07078, KDD 2026) shows LLM timing strategies degrade
out of regime over long horizons and broad universes. Gao,
Jiang & Yan (arXiv 2512.23847) provide a statistical detector for lookahead bias and
show LLM forecast skill collapses after the training cutoff.

What the critique literature largely lacks is **first-hand, longitudinal, fully
audited deployment data from the builder's side** — a system built in good faith, run
forward in broker practice for months, with every decision, moderation verdict, risk check, order, and cost
logged, and with the negative result published rather than shelved. Survivorship bias
ensures such reports are rare: people who build losing systems rarely document them.
ZenInvest's contribution is that field report, plus a cross-domain synthesis
that places the trading result inside the broader 2023–2026 evidence on LLM value.

**On novelty and publishability:** as a *position/critique* paper this would not be
novel — Alpha Illusion is that paper. As an **experience report / field note** it has
genuine novelty: we found no published account of a live, months-long, retail-scale,
multi-LLM committee deployment with committed reproducible baselines and honest
negative results. Realistic venues are arXiv q-fin.TR or cs.CE as a field note, an
experience-report track at a workshop (e.g., FinNLP, AI-in-finance workshops), or a
practitioner venue. A top-tier peer-reviewed publication would require more
statistical power than the frozen 90-day n=152 can provide — a limitation we state
plainly in §3.5. The 2026-07-21 integrity audit found 214 outcome rows but only 198
unique closed buy orders and 196 independently evaluable, decision-linked entries.
The 2026-08-08 guardrail review and continued accumulation past the 200-entry review
gate will materially strengthen the dataset; §9 sets out the publication path.

## 3. First-hand evidence: the ZenInvest broker-practice deployment

### 3.1 The system under test

ZenInvest implements the architecture that LLM-trading marketing describes, with
institutional-style discipline added:

- **Committee:** Claude (strategy synthesis over momentum, mean-reversion, and factor
  signals), GPT-4o (adversarial skeptic), Gemini (independent risk assessor), with
  multi-turn debate and deterministic (non-LLM) consensus aggregation.
- **Agentic research:** all three members hold budgeted tool loops over live web,
  news, sector, SEC EDGAR, and macro search (35 calls/cycle shared cap).
- **Deterministic risk:** 11 hard rules with absolute veto; no LLM can override.
- **Execution:** Trading 212 Practice API; order truth reconciled against the broker.
- **Audit trail:** every strategy decision, moderation verdict, risk check, research
  call, order, and per-provider cost is persisted (see `src/data/models.py`).
- **Learning:** shadow-only ML behind promotion gates; no model influences live
  execution.

The stack has run scheduled cycles on a VPS since early 2026 (project start
2026-02-22), up to three scheduled cycles per trading day (`cycle_times_local`).

### 3.2 Measured results

All figures are from the frozen, committed baselines
(`fixtures/dev/trade_loss_review_baseline_2026-07-11.json`,
`fixtures/dev/baseline_v6_north_star.json`) and
[TRADE_LOSS_REVIEW_BASELINE.md](TRADE_LOSS_REVIEW_BASELINE.md).

**30-day window ending 2026-07-11 (closed realized trades):**

| Metric | Value |
|--------|-------|
| Closed trades | 71 |
| Win rate | 32.4% (23W / 48L) |
| Net PnL | −£45.95 |
| Expectancy | −£0.65 / trade |
| Average gain/day | −0.99%/day |
| `big_winner_hit_rate` (gain/day ≥ 0.25%) | 12.7% |
| `big_loser_rate` (gain/day < −0.05%) | 62.0% |
| Losses with hold < 12 days | 46 of 48 |
| Wins with hold ≥ 12 days | 19 of 23 |

**90-day window (same freeze date):** 152 closed trades, `big_winner_hit_rate` 14.5%,
`big_loser_rate` 57.9%, expectancy −£0.53/trade.

**v6 learning dataset baseline (2026-06-14, 162 realized rows):** 30.9% fast winners,
54.3% big losers, 14.8% stalls.

#### Post-guardrail and integrity update (as of 2026-07-21)

Interim re-measure from live `data/investment_agent.db` via
`scripts/trade_loss_baseline_snapshot.py` and
[TRADE_LOSS_REVIEW_BASELINE.md](TRADE_LOSS_REVIEW_BASELINE.md) §5 — **not** a
replacement of the frozen baseline, and **not** the formal 2026-08-08 review.

| Window | Closed | Win rate | Net PnL | Expectancy | `big_winner` | `big_loser` | Notes |
|--------|--------|----------|---------|------------|--------------|-------------|-------|
| 30d rolling | 86 outcome rows | 24.4% (21W/65L) | −£693.24 | −£8.06 | 10.5% | 69.8% | Checklist **1/8** vs Jul-11 freeze |
| 90d rolling | 160 outcome rows | 30.6% | −£843.68 | −£5.27 | 13.8% | 63.8% | Still negative expectancy |
| All-time | **214 outcome rows** | — | −£1,354.09 | — | — | — | 198 unique closed buys; 196 decision-linked gate entries, so the 200-entry review gate is **not met** |

Exit mix remains attribution-limited: 61 of the 86 rolling-30d outcome rows have no
`exit_trigger_type`; the attributed rows are mostly `hard_exit`, `gain_realization`,
and `stagnation_exit`. Early shallow loss cuts in the rolling 30d window are still
**13** (checklist target ≤ 3). Rolling 30d expectancy and PnL are
**worse** than the freeze; we make **no causal claim** about the US-10.2/10.3
guardrails until the pre-registered 2026-08-08 comparison.

The 2026-07-21 maintenance audit repaired historical FIFO entry matching before this
remeasurement. The prior `202` figure counted raw outcome rows as if they were
independent completed trades. Gate evaluation now deduplicates partial/multiple exits
to one causal entry-outcome match and requires a BUY/QUEUED decision within ±1 hour,
leaving 196 eligible entries. Raw row counts remain useful for exit accounting but do
not establish statistical independence or promotion readiness.

The system is not making money. The interesting question is *why*, because the answer
is diagnosable from the audit trail rather than a shrug about market efficiency.

### 3.3 Loss attribution: what actually went wrong

**(a) Early discretionary exits were the strongest observed failure mechanism.** The July
2026 trade-loss investigation found an engineered asymmetry: profit-taking
(`gain_realization`) was blocked below +10%, while discretionary loss exits
(`hard_exit`) were allowed at any loss after 1–10 days — and the strategy LLM
systematically front-ran the deterministic stagnation (12d) and slow-bleed (10d)
rules with early loss cuts. 62 of 71 closes in the window were LLM-discretion market
exits. Positions held ≥ 12 days were almost all winners; positions cut early were
almost all losers. Mechanical protective exits (trailing stops / profit locks)
averaged **+21.3%** across four fills. This pattern is diagnostic, not causal: entry
quality may confound the relation between holding period and outcome, and four
mechanical exits are too few for a performance comparison. Guardrails patching this
(US-10.2/10.3) shipped 2026-07-11; the follow-up is due 2026-08-08.

**(b) Costs impose a high hurdle.** Projected LLM API spend of
£500–750/year against ~£10k capital is a 5–7.5% annual drag, plus 1–2% bid-ask spread
drag: roughly a **7–9%/year hurdle** before the first pound of profit.

**(c) No information edge has been demonstrated.** The signal inputs are eight textbook
indicators over free daily OHLCV (yfinance, Finnhub, Alpha Vantage) plus budgeted web
research. This deployment provides no evidence that committee reasoning adds
predictive value beyond those public inputs or a simple benchmark. This is consistent with
[COMPETITIVE_ANALYSIS.md](COMPETITIVE_ANALYSIS.md)'s gap table (data and indicators
*Critical*; execution *Major*; data frequency *Significant* vs professional systems).

**(d) The "adversarial" committee barely filters.** Moderation approves ~96% of
strategy proposals (CAUTION executes at a size haircut; only BLOCKED drops a trade).
Whether the multi-LLM debate earns its ~2× moderation cost is now a pre-registered
open question (US-11.4 committee ablation), not an assumption.

### 3.4 What the deployment did well

Honesty cuts both ways. The audit trail supports real positives:

- **Safety engineering worked.** Zero unintended live-capital exposure; deterministic
  risk vetoes, cost degradation ladder, and broker-truth reconciliation functioned as
  designed under months of unattended Practice operation. Drawdown is monitored and
  logged; Practice mode keeps state `ACTIVE` (CAUTIOUS/HALTED transitions are not
  enforced until a live account).
- **The system is diagnosable.** The exit-asymmetry bug was found *from the system's
  own logs* in days, with a frozen baseline and a falsifiable 4-week re-measurement.
  Most retail — and many commercial — systems cannot do this.
- **Cost control worked.** Multi-LLM operation was sustained within £2/£1/£1 daily
  provider budgets and a £60 monthly cap, with graceful degradation instead of
  failure.
- **The dataset is the asset.** The integrity-rebuilt database contains 198 unique
  closed buy orders, of which 196 have a causal decision link suitable for gate
  evaluation, with moderation telemetry, research logs, and benchmark-relative alpha
  (US-11.1). It is suitable for further analysis, although still small and observational.

### 3.5 Limitations of our evidence

- **Practice account.** No real fills, slippage, or market impact; PnL is
  paper-realistic, not real.
- **Small sample.** Frozen windows: n=71 (30d) / n=152 (90d). The 2026-07-21 audit has
  198 unique closed buy orders and 196 independent decision-linked gate entries. At
  the observed ~54–70% big-loser rate, the minimum
  detectable effect at these n is large (the exact power analysis is US-11.3); we can
  support "no evidence of edge," not a precise negative effect size.
- **Single deployment, single period.** One account, one market regime mix
  (2026 H1), one configuration lineage; no counterfactual control arm.
- **Confounded interventions.** Guardrail changes, prompt changes, and market drift
  overlap; the 2026-08-08 review compares against the frozen baseline but is not a
  randomized experiment.

These limitations are exactly why §4 leans on the external evidence base — and why
the external base's own limitations (below) make our audited field data
complementary rather than redundant.

## 4. The LLM-trading evidence landscape

This is a targeted evidence review, not a systematic review. We prioritized
forward-only or live evaluations, studies that audit temporal leakage and frictions,
and primary regulatory sources; citations were checked through 2026-07-18. “Audited
live alpha” means positive net performance over a disclosed forward period, with
costs, execution rules, and an inspectable record. Absence from this review is not
proof that no contrary evidence exists.

### 4.1 Live benchmarks show inconsistent results

The most informative public evidence is the small set of experiments that gave LLMs *real
or forward-simulated capital with no possibility of backtest contamination*:

- **Alpha Arena Season 1** (nof1.ai, Oct–Nov 2025): six frontier models traded
  $10,000 each of real capital in live crypto perpetuals. Final: GPT-5 −62.7%,
  Gemini 2.5 Pro −56.7%, Grok 4 −45.3%, Claude Sonnet 4.5 −30.8%; only Qwen3 Max
  (+22.3%) and DeepSeek V3.1 (+4.9%) finished positive. Nof1's own diagnosis: *"PnL
  was dominated by trading costs as agents over-traded and took quick, tiny gains
  that fees erased"* — the same overtrading/impatience failure mode we measured in
  §3.3(a).
- **TradeRank Arena** (2026, ongoing): 44 models, 6 completed seasons, 2,527 trades,
  $650k simulated capital. **42.6% of model-seasons finished profitable**, and
  season-to-season rankings reshuffle. This does not establish a no-edge base rate
  because payoffs and observations are not independent.
- **DeepFund** (arXiv 2503.18313): a live arena evaluating LLMs strictly on
  post-training-cutoff data; results show no consistent professional-grade fund
  management capability.

### 4.2 Backtests face material contamination risk

MarketSenseAI 2.0's widely-cited 125.9% (vs 73.5% index) is a backtest. The
lookahead-bias literature now explains why such numbers should be heavily discounted:
Gao, Jiang & Yan (arXiv 2512.23847) construct a "Lookahead Propensity" test and show
LLM forecast skill concentrates precisely on firm-dates the model plausibly memorized
in training and **collapses to zero after the training cutoff**; Glasserman & Lin (arXiv
2309.17322) found related distraction and lookahead effects in GPT sentiment
strategies; Profit Mirage (arXiv 2510.07920) demonstrates the same leakage in agent
frameworks. Alpha Illusion (arXiv 2605.16895) generalizes: reported Sharpe ratios
from FinMem/FinCon/TradingAgents-class systems cannot be distinguished from
contamination, friction omission, short-sample noise, and narrative fitting.

### 4.3 Regulators have acted against misleading AI claims

- Open-source "vibe trading" frameworks (e.g., HKUDS/Vibe-Trading), read carefully,
  label their performance numbers *illustrative* and recommend paper trading; the
  profit claims live in the social-media halo around them, not in the repos.
- The **CFTC** has a customer advisory titled *“AI Won't Turn Trading Bots into Money
  Machines.”* The **FTC**'s Operation AI Comply targeted deceptive AI earnings claims.
  Separate FTC data report **$12.5B in total US fraud losses in 2024**, including
  **$5.7B attributed to investment scams**. The **SEC** has settled cases involving
  false or misleading claims about investment advisers' use of AI.

### 4.4 Verdict

We found no public example meeting our stated standard for sustained, audited, live
LLM trading alpha. Existing results mix backtests, short live windows, and simulations
under incompatible protocols. Our deployment adds one transparent negative case; it
does not estimate the population performance of LLM traders.

## 5. Cross-domain evidence: measured LLM value outside trading

For context, we compare the deployment with controlled evidence from two
non-trading domains.

### 5.1 Software engineering: real value, real mirage — sometimes simultaneously

- **Positive RCT:** GitHub Copilot's controlled experiment (Peng et al., arXiv
  2302.06590) — a well-scoped greenfield task (HTTP server) — showed the treated
  group finishing **55.8% faster** (95% CI 21–89%).
- **Negative RCT:** METR's randomized trial (arXiv 2507.09089; 16 experienced
  open-source maintainers, 246 real issues in mature repos they knew deeply) found
  developers were **19% slower** with early-2025 AI tools — while estimating
  afterward that AI had made them **20% faster**. The perception–reality gap is the
  headline: self-report is not measurement.
- **Synthesis:** LLM coding value is real and large where the task is well-specified,
  the codebase is unfamiliar or greenfield, and verification is cheap (tests,
  compiler). It shrinks or inverts where deep tacit context dominates and review cost
  eats the generation savings.

### 5.2 Customer support: the cleanest positive evidence

Brynjolfsson, Li & Raymond (NBER w31161; 5,179 agents, staggered rollout) found a
generative-AI assistant raised issues-resolved-per-hour by **14% on average and 34%
for novice agents**, with no loss of customer satisfaction and improved retention.
The mechanism matters: the model diffuses the tacit knowledge of top performers to
the rest — augmentation with a human in the loop, in a domain where errors are cheap
and correctable.

### 5.3 Autonomous agents: account for supervision cost

Position work on “agentic ROI” (arXiv 2505.17767) argues that usefulness depends on
information quality, completion time, and operating cost. Our deployment adds error
review and intervention cost to that accounting.

## 6. A taxonomy of claim failure modes

| # | Failure mode | Mechanism | Canonical example |
|---|--------------|-----------|-------------------|
| 1 | **Backtest contamination** | Model memorized the outcome period (lookahead bias); frictions omitted | LLM trading backtests (arXiv 2512.23847) |
| 2 | **Short-window luck** | Small n, trending market, survivor amplification | Alpha Arena winners' two-week returns |
| 3 | **Perception–reality gap** | Users *feel* faster/better; measurement disagrees | METR: −19% actual vs +20% perceived |
| 4 | **Simulation quoted as result** | "Illustrative" dashboards circulate as track records | Vibe-trading marketing halo |
| 5 | **Aggregate masking** | Averages hide regime/segment failure | A policy profitable in RISK_ON only; roadmap VER-1 / US-11.2 will stratify promotion gates by regime |
| 6 | **Cost-blind accounting** | Gross gains quoted; API, review, and error costs excluded | Our 7–9%/yr hurdle on £10k |
| 7 | **AI washing / fraud** | No AI, or no trading, behind the claim | FTC/CFTC enforcement docket |
| 8 | **Autonomy overreach** | Errors become costly when actions lack independent checks | Our early discretionary exits |

## 7. Where LLMs genuinely add value — recommendations

The evidence supports a simple discriminator: **LLMs add value in proportion to how
cheaply their errors can be caught, and destroy value in proportion to how much
autonomous authority they hold over irreversible outcomes.**

**Strong evidence of value (adopt):**

1. **Novice uplift in supported workflows** — support agents improved 34% in the
   cited study; the evidence suggests diffusion of expert practices.
2. **Drafting, summarization, and synthesis under human review** — documents, code
   in greenfield/well-specified settings, research digests, literature triage. This
   paper itself is an instance of the pattern.
3. **Structured extraction and transformation** — where output is checkable by
   schema, tests, or reconciliation.
4. **Research augmentation with citations surfaced** — the analyst reviews the
   evidence and retains decision authority.
5. **Conversational operations over audited actions** — ZenInvest's Slack/chat
   operator surface works precisely because every action is confirm-gated and logged.

**Weak or negative evidence (avoid, or gate hard):**

1. **LLMs as a trading information edge** — this deployment and the reviewed live
   benchmarks do not establish one.
2. **Unsupervised long-horizon autonomy over irreversible actions** — trading,
   deletion, publication, payment. This deployment's early discretionary exits show
   the need for independent checks.
3. **Expert-workflow substitution in deeply familiar contexts** — METR's negative
   RCT; review cost can exceed generation savings.
4. **Unverified generation in high-stakes domains** — medical, legal, financial
   output that acts on the world without qualified review.

**Design translation (already ZenInvest architecture rules, now evidence-backed):**
keep risk deterministic; make every LLM authority kill-switchable; measure with
benchmark-relative alpha (US-11.1 shipped) and regime-stratified promotion gates
(VER-1 / US-11.2, pipeline); freeze baselines before interventions; treat the audit
trail as the product. The system's honest instrumentation — not its trading — is what
has proven valuable.

## 8. A checklist for evaluating any "AI makes money / saves X%" claim

1. Is the number from a **live forward test** or a backtest? If backtest: does the
   evaluation window postdate the model's training cutoff?
2. Is it **net of all costs** (API, infrastructure, human review, error correction)?
3. What is **n**, and what effect size could that n actually detect?
4. Is performance **stratified** (by regime, user skill, task type), or an aggregate?
5. Is it **measured** or self-reported? (METR: those can point in opposite directions.)
6. Who **audits** the number — and does the claimant survive the FTC/SEC standard
   they would be held to if the claim were in a prospectus?
7. Is there a **control arm** — what would the baseline (index fund, unassisted
   worker, template) have achieved?
8. Would the claimant **publish a negative result**? (Survivorship check: this
   repository does.)

## 9. Publication path for this work

- **Now (done in this revision):** working paper committed to the repository and the
  public mirror; findings folded into
  [COMPETITIVE_ANALYSIS.md](COMPETITIVE_ANALYSIS.md) and the roadmap. A
  submission-ready LaTeX version (verified BibTeX, arXiv preprint layout) lives at
  [`papers/arxiv/`](../papers/arxiv/) with the build and submission checklist.
- **After 2026-08-08:** incorporate the pre-registered guardrail-review outcome
  (§3.3(a)) — a before/after natural experiment against a frozen baseline.
- **At ≥200 independent, decision-linked closes (196 on 2026-07-21):** incorporate
  the US-11.3 power analysis and US-11.4 committee-ablation result once those stories
  ship, giving the field note its two most publishable ingredients (a
  pre-registered ablation of multi-LLM debate value, and power-calibrated
  negative-result bounds).
- **Then:** submit to arXiv (q-fin.TR, cross-list cs.CE) as an experience
  report/field note, and to a suitable workshop. Claims stay scoped to what n
  supports: *an audited negative case study, its observed failure mechanisms, and
  the conditions under which related evidence finds LLM value.*

## 10. Conclusion

We built a multi-LLM trading system, ran it in a broker practice environment, and
measured negative expectancy. Early discretionary exits, high costs, and unproven
incremental signal value are the leading observed explanations, but the observational
design cannot isolate their causal effects. The broader evidence does not yet
establish sustained live trading alpha under comparable, auditable protocols. LLMs
can nevertheless improve bounded workflows such as customer support and
well-specified coding tasks. The practical lesson is to measure net value and keep
independent checks around consequential actions.

---

## References

**ZenInvest first-hand evidence (reproducible in-repo)**

- Frozen loss baseline: `fixtures/dev/trade_loss_review_baseline_2026-07-11.json`;
  procedure: [TRADE_LOSS_REVIEW_BASELINE.md](TRADE_LOSS_REVIEW_BASELINE.md)
- North-star baseline: `fixtures/dev/baseline_v6_north_star.json`;
  definitions: [OPERATING_TARGETS.md](OPERATING_TARGETS.md)
- Verification gates: `src/learning/evaluation/gates.py`;
  [DECISION_QUALITY_EVALUATION.md](DECISION_QUALITY_EVALUATION.md)

**Live LLM-trading experiments**

- Alpha Arena (nof1.ai): https://nof1.ai/ — Season 1 results coverage:
  https://www.iweaver.ai/blog/alpha-arena-ai-trading-season-1-results/ ;
  https://forklog.com/en/four-out-of-six-ai-models-suffer-losses-in-trading-tournament/
- TradeRank Arena benchmark: https://www.traderank.ai/llm-trading-benchmark
- DeepFund — Li, Shi, Luo & Tang, "Will LLMs be Professional at Fund Investment?
  DeepFund: A Live Arena Perspective": https://arxiv.org/abs/2503.18313

**LLM-trading critique and contamination**

- The Alpha Illusion: https://arxiv.org/abs/2605.16895
- Profit Mirage (information leakage): https://arxiv.org/abs/2510.07920
- TradeTrap (reliability/faithfulness): https://arxiv.org/abs/2512.02261
- FINSABER — Li, Kim, Cucuringu & Ma, "Can LLM-based Financial Investing Strategies
  Outperform the Market in Long Run?" (KDD 2026): https://arxiv.org/abs/2505.07078
- Gao, Jiang & Yan, "Detecting Lookahead Bias in LLM Forecasts":
  https://arxiv.org/abs/2512.23847
- Glasserman & Lin, "Assessing Look-Ahead Bias in Stock Return Predictions Generated
  By GPT Sentiment Analysis": https://arxiv.org/abs/2309.17322
- MarketSenseAI 2.0 (backtest, for contrast): https://arxiv.org/abs/2502.00415

**Regulatory and fraud record**

- CFTC, "AI Won't Turn Trading Bots into Money Machines":
  https://www.cftc.gov/LearnAndProtect/AdvisoriesAndArticles/AITradingBots.html
- FTC, Operation AI Comply:
  https://www.ftc.gov/news-events/news/press-releases/2024/09/ftc-announces-crackdown-deceptive-ai-claims-schemes
- FTC, 2024 fraud losses ($12.5B total; $5.7B investment scams):
  https://www.ftc.gov/news-events/news/press-releases/2025/03/new-ftc-data-show-big-jump-reported-losses-fraud-125-billion-2024
- SEC, AI-washing enforcement against two investment advisers:
  https://www.sec.gov/newsroom/press-releases/2024-36

**Cross-domain LLM value evidence**

- Peng et al., Copilot RCT (+55.8%): https://arxiv.org/abs/2302.06590
- METR RCT (−19% vs +20% perceived): https://arxiv.org/abs/2507.09089 ;
  https://metr.org/blog/2025-07-10-early-2025-ai-experienced-os-dev-study/
- Brynjolfsson, Li & Raymond, Generative AI at Work (NBER w31161):
  https://www.nber.org/papers/w31161
- Agentic ROI position paper: https://arxiv.org/abs/2505.17767

**Vibe-trading landscape (claims reviewed)**

- HKUDS/Vibe-Trading: https://github.com/HKUDS/Vibe-Trading
- Vibe-trading guides/marketing (illustrative-numbers caveat):
  https://dailyaiworld.com/blogs/vibe-trading-ai-agent-guide-2026
- virattt/ai-hedge-fund (explicitly educational): https://github.com/virattt/ai-hedge-fund
