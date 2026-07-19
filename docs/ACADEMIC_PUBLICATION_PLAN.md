---
title: Academic Publication Plan
tags: [research, publication, evaluation, preregistration]
status: active
last_updated: 2026-07-19
related: [HONEST_AI_VALUE_REVIEW.md, TRADE_LOSS_REVIEW_BASELINE.md, DECISION_QUALITY_EVALUATION.md, SOPHISTICATION_ROADMAP.md]
---

# Academic Publication Plan

## Objective

Develop the current audited field note into a serious empirical paper about the
incremental value and failure modes of LLM components in a trading decision system.
The target contribution is a reproducible negative-result study, not a claim that one
deployment represents all LLM trading systems.

## Research questions

1. Does LLM-guided trading improve net, benchmark-relative outcomes over deterministic
   baselines using the same information set?
2. Does multi-LLM moderation improve decisions enough to justify its cost?
3. Do deterministic exit constraints reduce harmful early loss realization?
4. How do results vary by market regime, strategy family, holding period, and cost
   assumption?

Freeze the hypotheses, endpoints, exclusions, and analysis code before each forward
comparison. Exploratory findings must be labelled separately.

## Evidence programme

### Gate A — Measurement validity

- Define the analysis unit and a canonical decision-to-order-to-outcome join.
- Reconcile fills, GBP wallet impact, timestamps, costs, benchmark returns, and missing
  outcomes.
- Publish a data dictionary, exclusion flow, and immutable dataset hashes.
- Complete US-11.3 power analysis before interpreting null results.

**Exit criterion:** an independent script reproduces every table from frozen artifacts.

### Gate B — Baselines and counterfactuals

Compare the deployed policy with:

- buy-and-hold and cash;
- the relevant market or sector benchmark;
- deterministic signals and exits without LLM discretion;
- single-strategy-LLM decisions without moderation;
- the full multi-LLM committee, net of API and trading costs.

Historical replay is supportive only. The primary evidence must be forward-only or use
a pre-specified assignment rule that prevents lookahead.

**Exit criterion:** identical instruments, timestamps, capital constraints, and cost
assumptions across policies.

### Gate C — Pre-registered interventions

1. Complete the 2026-08-08 exit-guardrail review against the 2026-07-11 freeze.
2. Run US-11.4 committee ablation with the primary endpoint and stopping rule fixed in
   advance.
3. If operationally safe, randomize eligible decisions between approved policy variants;
   otherwise use shadow execution with a deterministic assignment schedule.

Primary endpoints should be benchmark-relative net return and expectancy. Report win
rate, drawdown, turnover, calibration, and error categories as secondary outcomes.

**Exit criterion:** effect estimates include uncertainty intervals, sample counts,
missingness, and sensitivity to costs.

### Gate D — Robustness

- Stratify by regime and strategy only where power permits.
- Use block bootstrap or another method that respects temporal dependence.
- Test reasonable spread, slippage, API-cost, and holding-period assumptions.
- Report results with and without outliers; never select the preferred version.
- Audit contamination, survivorship, prompt changes, and overlapping interventions.

**Exit criterion:** the principal conclusion survives the declared sensitivity suite, or
the paper reports clearly that it does not.

### Gate E — Reproducibility and external review

- Release a sanitized analysis dataset or a schema-compatible synthetic substitute if
  broker terms or privacy prevent raw release.
- Release analysis code, environment lockfile, pre-registration, and generated tables.
- Obtain one quantitative-finance review and one experimental-methods review.
- Record author/LLM contributions, conflicts, funding, broker-practice status, and data
  limitations.

**Exit criterion:** a fresh checkout can rebuild the paper and reproduce all public
results without private infrastructure.

## Statistical commitments

- State the minimum detectable effect before collecting the confirmatory sample.
- Use effect sizes and confidence intervals; do not treat `p > 0.05` as proof of no
  effect.
- Correct or explicitly limit multiple subgroup comparisons.
- Keep confirmatory, secondary, and exploratory analyses visibly separate.
- Do not claim causality from the current observational hold-time associations.

## Paper structure

1. Research question and contribution
2. Related work and evidence-selection method
3. System and information boundary
4. Pre-registered hypotheses and evaluation design
5. Data, baselines, costs, and statistical power
6. Results with uncertainty and robustness checks
7. Failure-mechanism analysis
8. Limitations, governance, and reproducibility

Move operational detail that is not needed to judge validity into appendices.

## Publication ladder

1. **Working paper:** maintain the repository version and frozen artifacts.
2. **arXiv field note:** submit only after Gates A–C and internal sign-off.
3. **Workshop experience report:** seek methodological feedback and document revisions.
4. **Peer-reviewed paper:** pursue after adequate forward sample size, ablation results,
   robustness checks, and reproducible public artifacts.

Candidate venue selection should follow the finished contribution: quantitative finance
for trading evaluation, empirical software/AI for agent evaluation, or a finance-ML
workshop for an experience report. Do not choose a venue before the evidence design is
fixed.

## Version and claim control

For every release, record the code SHA, data freeze, model versions, prompts, market
window, broker mode, capital assumption, and paper version. Update the canonical
Markdown first, then synchronize the LaTeX preprint. Any statement stronger than the
design supports blocks submission.
