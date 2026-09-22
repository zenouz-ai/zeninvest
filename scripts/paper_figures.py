#!/usr/bin/env python3
"""Paper figure and number generation for the US-13.x field note.

Renders F0–F7 from *committed* fixtures only and emits numbers.tex so the
markdown and the arXiv preprint cannot drift (docs/archive/PAPER_V2_REVIEW_AND_PLAN.md §6).

Usage:
    python3 scripts/paper_figures.py
    python3 scripts/paper_figures.py --output-dir papers/arxiv/figures

No database access. Do not point this script at data/investment_agent.db.
"""

from __future__ import annotations

import argparse
import json
import math
from math import comb
import sys
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = REPO_ROOT / "fixtures" / "dev"
FREEZE_JSON = FIXTURES / "trade_loss_review_baseline_2026-07-11.json"
REVIEW_JSON = FIXTURES / "trade_loss_review_2026-08-24.json"
EXTRACT_JSON = FIXTURES / "paper" / "extract.json"

INK = "#1a1a1a"
MUTED = "#8a8a8a"
GAIN = "#4a7c59"
LOSS = "#a83232"
RULE = "#c9c9c9"
FILL = "#e8e8e8"


def two_sample_proportion_mde(p: float, n1: int, n2: int, z_sum: float) -> float:
    """Wald MDE for a two-sample proportion difference at (n1, n2)."""
    if n1 <= 0 or n2 <= 0:
        return float("inf")
    p_clipped = min(max(float(p), 1e-12), 1.0 - 1e-12)
    return float(z_sum) * math.sqrt(p_clipped * (1.0 - p_clipped) * (1.0 / n1 + 1.0 / n2))


def fisher_exact_2x2(a: int, b: int, c: int, d: int) -> float:
    """Two-sided Fisher exact p for [[a, b], [c, d]].

    Sums the probability of every table at least as extreme as the observed
    one. Exact at the small n these windows carry, where chi-square is not.
    """
    n = a + b + c + d
    row1, row2, col1 = a + b, c + d, a + c

    def table_p(x: int) -> float:
        return comb(row1, x) * comb(row2, col1 - x) / comb(n, col1)

    observed = table_p(a)
    return min(
        1.0,
        sum(
            table_p(x)
            for x in range(max(0, col1 - row2), min(row1, col1) + 1)
            if table_p(x) <= observed + 1e-12
        ),
    )


def wilson(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = successes / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, centre - half), min(1.0, centre + half))


def _style(plt) -> None:
    plt.rcParams.update(
        {
            "figure.dpi": 150,
            "savefig.dpi": 150,
            "font.size": 9,
            "axes.edgecolor": MUTED,
            "axes.labelcolor": INK,
            "text.color": INK,
            "xtick.color": INK,
            "ytick.color": INK,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "figure.facecolor": "white",
            "axes.facecolor": "white",
        }
    )


def _display_path(path: Path) -> str:
    """Return a repo-relative path when possible, otherwise an absolute path."""
    resolved = path.resolve()
    try:
        return str(resolved.relative_to(REPO_ROOT))
    except ValueError:
        return str(resolved)


def _save(fig, output_dir: Path, name: str) -> list[str]:
    written = []
    for ext in ("pdf", "png"):
        path = output_dir / f"{name}.{ext}"
        fig.savefig(path, bbox_inches="tight", facecolor="white")
        written.append(_display_path(path))
    return written


def figure_f0(plt, extract: dict, output_dir: Path) -> list[str]:
    """Authority diagram: LLM committee vs deterministic veto."""
    from matplotlib.patches import FancyBboxPatch, FancyArrowPatch

    fig, ax = plt.subplots(figsize=(8.4, 4.4))
    ax.set_xlim(0, 10)
    ax.set_ylim(0.1, 6.1)
    ax.axis("off")

    def box(x, y, w, h, text, facecolor=FILL):
        p = FancyBboxPatch(
            (x, y), w, h, boxstyle="round,pad=0.04,rounding_size=0.08",
            facecolor=facecolor, edgecolor=INK, linewidth=0.9,
        )
        ax.add_patch(p)
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=7.5, color=INK)

    def arrow(x1, y1, x2, y2):
        ax.add_patch(
            FancyArrowPatch(
                (x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=8,
                color=INK, lw=0.8, shrinkA=0, shrinkB=0,
            )
        )

    # Live path, left to right: data -> strategy -> moderation -> consensus ->
    # deterministic veto -> broker. Governance sits below, wired to nothing.
    box(0.15, 4.35, 1.85, 1.05, "Market data\n(OHLCV, news,\nfilings)")
    box(2.45, 4.35, 2.0, 1.05, "Claude strategy\n(momentum / MR\n/ factor)")
    box(4.9, 5.15, 2.0, 0.62, "GPT-4o skeptic")
    box(4.9, 4.35, 2.0, 0.62, "Gemini risk assessor")
    box(7.35, 4.35, 2.5, 1.05, "Deterministic\nconsensus\n(not an LLM)")
    box(4.55, 2.35, 3.0, 1.05, f"{extract['config']['risk_rule_count']} hard risk rules\nABSOLUTE VETO", facecolor="#d8d8d8")
    box(8.15, 2.35, 1.7, 1.05, "Broker\npractice API")

    arrow(2.0, 4.88, 2.45, 4.88)
    arrow(4.45, 5.05, 4.9, 5.46)                       # strategy -> skeptic
    arrow(4.45, 4.70, 4.9, 4.66)                       # strategy -> risk assessor
    arrow(6.9, 5.46, 7.35, 5.10)                       # skeptic -> consensus
    arrow(6.9, 4.66, 7.35, 4.66)                       # risk assessor -> consensus
    arrow(7.55, 4.35, 6.95, 3.42)                      # consensus -> veto
    ax.text(7.62, 3.82, "proposed order", fontsize=6.8, color=MUTED, ha="left")
    arrow(7.55, 2.88, 8.15, 2.88)                      # veto -> broker
    ax.text(7.60, 3.02, "pass", fontsize=6.8, color=MUTED, ha="left")

    # Governance layer: present, and deliberately unwired to the live path.
    box(0.15, 0.30, 4.2, 1.35, "Shadow ML / memory\nOFF the live path\n(promotion gates; never auto-pass)")
    box(4.9, 0.30, 4.95, 1.35, "Kill switches\ndebate_enabled · early_wide_stop\ncost-degradation ladder · pause")
    ax.plot([2.25, 2.25], [1.65, 2.35], color=MUTED, lw=0.9, ls=(0, (3, 3)))
    ax.plot([2.05, 2.45], [2.10, 2.30], color=MUTED, lw=0.9)
    ax.plot([2.05, 2.45], [2.30, 2.10], color=MUTED, lw=0.9)
    ax.text(2.60, 2.05, "no wire into the live path", fontsize=6.8, color=MUTED, va="center")

    ax.set_title(
        "Where model discretion ends: committee proposes, deterministic code disposes",
        fontsize=9, loc="left", color=INK, pad=8,
    )
    fig.text(
        0.01, -0.02,
        "Live path is left-to-right. Shadow learning has no import into strategy, moderation, or risk. "
        "Wave 1 early-wide stops are a kill-switchable config; no outcome is claimed before the 8 Sep close-out.",
        fontsize=7, color=MUTED,
    )
    return _save(fig, output_dir, "f0_authority_diagram")


def figure_f1(plt, extract: dict, output_dir: Path) -> list[str]:
    """Interrupted time series of 30-day rolling expectancy."""
    pts = extract["rolling_30d"]["points"]
    dates = [p["date"] for p in pts]
    exp = [p["expectancy_gbp"] if p["expectancy_gbp"] is not None else float("nan") for p in pts]
    shallow = [p["early_shallow_loss_cuts"] for p in pts]

    import matplotlib.dates as mdates

    xs = [datetime.fromisoformat(d) for d in dates]
    fig, (ax, ax2) = plt.subplots(
        2, 1, figsize=(8.2, 4.6), sharex=True,
        gridspec_kw={"height_ratios": [2.4, 1.0], "hspace": 0.08},
    )
    ax.plot(xs, exp, "-o", color=INK, lw=1.4, ms=4, zorder=3)
    ax.axhline(0, color=MUTED, lw=0.8)
    ymin = min(v for v in exp if v == v)
    for m in extract["rolling_30d"]["intervention_markers"]:
        if m["date"] == "2026-08-24":
            continue
        d = datetime.fromisoformat(m["date"])
        ax.axvline(d, color=RULE, lw=0.9, ls="--", zorder=1)
        ax2.axvline(d, color=RULE, lw=0.9, ls="--", zorder=1)
        ax.annotate(
            m["label"], (d, ymin - 1.4),
            fontsize=6.5, color=MUTED, rotation=90, va="bottom", ha="right",
        )
    ax.annotate(
        "Wave 1 24 Aug (unmeasured)",
        (xs[-1], max(exp) - 0.4),
        fontsize=6.5, color=MUTED, ha="right",
    )
    ax.set_ylabel("30d expectancy (GBP / trade)")
    ax.set_title(
        "The diagnosed mechanism went to zero; expectancy did not follow",
        fontsize=9, loc="left",
    )
    ax.grid(axis="y", color=RULE, lw=0.5)
    ax.set_axisbelow(True)

    ax2.bar(xs, shallow, color=MUTED, width=4.0, zorder=2)
    ax2.set_ylabel("Shallow LLM cuts")
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
    ax2.tick_params(axis="x", labelsize=7)
    ax2.grid(axis="y", color=RULE, lw=0.5)
    ax2.set_axisbelow(True)
    fig.text(
        0.0, -0.04,
        "Closed interval: sell_timestamp in [date−30d, date] on the repaired ledger. "
        "11 Jul reconstructed window ≠ committed freeze (FIFO repair). Lower panel: early shallow LLM cuts.",
        fontsize=7, color=MUTED,
    )
    return _save(fig, output_dir, "f1_interrupted_expectancy")


def figure_f2(plt, extract: dict, output_dir: Path) -> list[str]:
    """Hold-time outcome curve."""
    buckets = extract["hold_time"]["buckets"]
    labels = [b["bucket"] for b in buckets]
    rates = [b["win_rate"] * 100 for b in buckets]
    ns = [b["n"] for b in buckets]
    fig, ax = plt.subplots(figsize=(6.8, 3.5))
    colors = [LOSS if r < 50 else GAIN for r in rates]
    ax.bar(range(len(labels)), rates, color=colors, width=0.65, zorder=2)
    ax.axhline(50, color=MUTED, ls="--", lw=1.0, zorder=1)
    ax.axvline(2.5, color=INK, ls=":", lw=1.0, zorder=1)
    ax.annotate("12-day line", (2.55, 72), fontsize=7.5, color=INK)
    for i, (r, n) in enumerate(zip(rates, ns)):
        ax.annotate(f"{r:.0f}%\nn={n}", (i, r + 1.5), ha="center", fontsize=7.5, color=INK)
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels)
    ax.set_ylabel("Win rate (%)")
    ax.set_ylim(0, 90)
    ht = extract["hold_time"]
    ax.set_title(
        f"Hold-time association is large and non-monotone   "
        f"≥12d {ht['ge12d']['win_rate']*100:.1f}% vs <12d {ht['lt12d']['win_rate']*100:.1f}%  "
        f"(Fisher OR {ht['fisher_or']}, p = {ht['fisher_p']:.1e})",
        fontsize=9, loc="left",
    )
    ax.grid(axis="y", color=RULE, lw=0.5)
    ax.set_axisbelow(True)
    fig.text(
        0.0, -0.06,
        "Observational on realized outcome rows to 23 Aug 2026 (n=278). "
        "Survivor bias: names that can be held 12 days are not a random subset. The 8–12d trough is slow-bleed.",
        fontsize=7, color=MUTED,
    )
    return _save(fig, output_dir, "f2_hold_time")


def figure_f3(plt, freeze: dict, review: dict, extract: dict, output_dir: Path) -> list[str]:
    hold = review["hold_significance_all_time"]
    all_time_wins = hold["ge12_wins"] + hold["lt12_wins"]
    all_time_n = hold["n"]
    m = review["metrics_30d_2026-08-23"]
    aug_n = m["closed_trades"]
    aug_wins = round(m["win_rate_pct"] / 100 * aug_n)
    pg = extract["entry_quality"]["post_guardrail_sell_on_or_after_2026-07-12"]

    points = [
        ("30d to 11 Jul\n(pre-registered freeze)", freeze["wins"], freeze["closed_trades"]),
        ("30d to 23 Aug", aug_wins, aug_n),
        ("Post-guardrail\n(from 12 Jul)", pg["wins"], pg["n"]),
        ("All-time closes\n(to 23 Aug)", all_time_wins, all_time_n),
    ]

    fig, ax = plt.subplots(figsize=(6.8, 3.5))
    for i, (label, wins, n) in enumerate(points):
        p = wins / n
        lo, hi = wilson(wins, n)
        ax.plot([i, i], [lo * 100, hi * 100], color=INK, lw=1.4, zorder=2)
        ax.plot([i], [p * 100], "o", color=INK, ms=7, zorder=3)
        ax.annotate(
            f"{p*100:.1f}%\nn={n}",
            (i, p * 100), textcoords="offset points", xytext=(12, -4),
            fontsize=8, color=INK,
        )

    breakeven = review["llm_vs_coin"]["breakeven_win_rate_at_payoff"] * 100
    ax.axhline(50, color=MUTED, ls="--", lw=1.1, zorder=1)
    ax.axhline(breakeven, color=LOSS, ls=":", lw=1.3, zorder=1)
    ax.annotate("coin toss (50%)", (-0.42, 50.8), fontsize=8, color=MUTED, va="bottom")
    ax.annotate(
        f"break-even at observed payoff (~{breakeven:.0f}%)",
        (-0.42, breakeven + 0.8), fontsize=8, color=LOSS, va="bottom",
    )
    ax.set_xticks(range(len(points)))
    ax.set_xticklabels([p[0] for p in points], fontsize=7.5)
    ax.set_xlim(-0.5, 3.5)
    ax.set_ylim(15, 75)
    ax.set_ylabel("Win rate (%)")
    coin = review["llm_vs_coin"]
    ax.set_title(
        "Entry selection does not beat a coin toss\n"
        f"All-time {coin['all_time_win_rate']*100:.1f}% vs 50%, "
        f"binomial p = {coin['all_time_binom_p_vs_50']:.1e}; "
        f"post-guardrail {pg['win_rate']*100:.1f}%, p = {pg['binom_p_vs_50']:.2f}",
        fontsize=9, loc="left",
    )
    ax.grid(axis="y", color=RULE, lw=0.6)
    ax.set_axisbelow(True)
    fig.text(
        0.0, -0.06,
        "Bars are 95% Wilson intervals. Observational: no randomised control arm. "
        "11 Jul bar is the committed freeze, not a reconstructed window.",
        fontsize=7, color=MUTED,
    )
    return _save(fig, output_dir, "f3_entry_vs_coin_toss")


def figure_f4(plt, review: dict, extract: dict, output_dir: Path) -> list[str]:
    m = review["metrics_30d_2026-08-23"]
    ch = extract.get("exit_channels_30d_2026-08-23") or {}
    named = [
        (
            "Gain\nrealization",
            ch.get("gain_realization", {}).get("pnl_gbp", m["gain_realization_pnl_gbp"]),
            ch.get("gain_realization", {}).get("n", m["gain_realization_n"]),
        ),
        (
            "Slow-bleed\n(determ., ~10d)",
            ch.get("slow_bleed", {}).get("pnl_gbp", m["slow_bleed_pnl_gbp"]),
            ch.get("slow_bleed", {}).get("n", m["slow_bleed_n"]),
        ),
        (
            "Broker stop\n(unattributed)",
            ch.get("unattributed_broker_stop", {}).get("pnl_gbp", m["unattributed_stop_pnl_gbp"]),
            ch.get("unattributed_broker_stop", {}).get("n", m["unattributed_stop_n"]),
        ),
        (
            "Unlabelled\nhard_exit",
            ch.get("hard_exit_unlabelled", {}).get("pnl_gbp", -124.76),
            ch.get("hard_exit_unlabelled", {}).get("n", 4),
        ),
    ]
    # Residual after the four named channels should be near the stagnation leftover.
    total = m["total_pnl_gbp"]
    residual = total - sum(v for _, v, _ in named)
    bars = named + [("Other\n(residual)", residual, None)]

    fig, ax = plt.subplots(figsize=(8.4, 3.8))
    running = 0.0
    for i, (label, value, n) in enumerate(bars):
        colour = GAIN if value >= 0 else LOSS
        ax.bar(i, value, bottom=running, color=colour, width=0.6, zorder=2)
        ax.annotate(
            f"{'+' if value >= 0 else ''}£{value:,.0f}" + (f"\nn={n}" if n else ""),
            (i, running + value / 2), ha="center", va="center",
            fontsize=8, color="white", weight="bold",
        )
        running += value
        if i < len(bars) - 1:
            ax.plot([i + 0.3, i + 0.7], [running, running], color=MUTED, lw=0.8, ls="--", zorder=1)

    ax.bar(len(bars), total, color=INK, width=0.6, zorder=2)
    ax.annotate(
        f"£{total:,.0f}", (len(bars), total / 2),
        ha="center", va="center", fontsize=8, color="white", weight="bold",
    )
    ax.axhline(0, color=INK, lw=0.9)
    ax.set_xticks(range(len(bars) + 1))
    ax.set_xticklabels([b[0] for b in bars] + ["30d net"], fontsize=8)
    ax.set_ylabel("Realized PnL (GBP)")
    ax.set_title(
        "Where the money goes: 30 days to 2026-08-23\n"
        "LLM profit-taking is the only positive channel; the losses are mechanical exits",
        fontsize=9, loc="left",
    )
    ax.grid(axis="y", color=RULE, lw=0.6)
    ax.set_axisbelow(True)
    fig.text(
        0.0, -0.08,
        "Unlabelled hard_exit (−£124.76, n=4) is taken from the live attribution join at the freeze; "
        "residual is stagnation and unclassified remainder.",
        fontsize=7, color=MUTED,
    )
    return _save(fig, output_dir, "f4_exit_channel_waterfall")


def figure_f5(plt, freeze: dict, review: dict, extract: dict, output_dir: Path) -> list[str]:
    """Three-point like-for-like scorecard: 11 Jul replay → 9 Aug → 23 Aug."""
    w = extract["windows_30d_closed_interval"]
    replay = extract["freeze_reconstruction"]["replay_30d_ending_2026-07-11_on_repaired_ledger"]
    aug9 = w["2026-08-09"]
    aug23 = w["2026-08-23"]
    t = freeze["targets_4w"]
    rows = [
        ("Win rate (%)", [replay["win_rate_pct"], aug9["win_rate_pct"], aug23["win_rate_pct"]], t["win_rate_pct_min"], "higher"),
        (
            "Big-winner hit (%)",
            [replay["big_winner_hit_rate"] * 100, aug9["big_winner_hit_rate"] * 100, aug23["big_winner_hit_rate"] * 100],
            t["big_winner_hit_rate_min"] * 100,
            "higher",
        ),
        (
            "Big-loser rate (%)",
            [replay["big_loser_rate"] * 100, aug9["big_loser_rate"] * 100, aug23["big_loser_rate"] * 100],
            t["big_loser_rate_max"] * 100,
            "lower",
        ),
        (
            "Expectancy (GBP)",
            [replay["expectancy_gbp"], aug9["expectancy_gbp"], aug23["expectancy_gbp"]],
            t["expectancy_gbp_min"],
            "higher",
        ),
        (
            "30d net PnL (GBP)",
            [replay["total_pnl_gbp"], aug9["total_pnl_gbp"], aug23["total_pnl_gbp"]],
            None,
            "higher",
        ),
    ]
    xs = [0, 1, 2]
    labels = ["11 Jul\nreplay", "9 Aug", "23 Aug"]
    fig, axes = plt.subplots(1, len(rows), figsize=(10.2, 3.3))
    for ax, (title, vals, target, direction) in zip(axes, rows):
        improved = (vals[-1] > vals[0]) if direction == "higher" else (vals[-1] < vals[0])
        colour = GAIN if improved else LOSS
        ax.plot(xs, vals, "-o", color=colour, lw=1.5, ms=5)
        for x, v in zip(xs, vals):
            ax.annotate(f"{v:,.1f}", (x, v), textcoords="offset points", xytext=(0, 7), ha="center", fontsize=7)
        if target is not None:
            ax.axhline(target, color=MUTED, ls="--", lw=1.0)
        ax.set_xticks(xs)
        ax.set_xticklabels(labels, fontsize=7)
        ax.set_xlim(-0.35, 2.35)
        ax.set_title(title, fontsize=8, loc="left")
        ax.grid(axis="y", color=RULE, lw=0.5)
        ax.set_axisbelow(True)
        ax.margins(y=0.28)
    fig.suptitle(
        "Like-for-like scorecard: mechanism to zero; win rate n.s., big-winner mix differed nominally   "
        f"(checklist {aug9['checklist_pass_count']}/8 on 9 Aug → "
        f"{aug23['checklist_pass_count']}/8 on 23 Aug; "
        f"early shallow LLM cuts 13 → {aug23['early_shallow_loss_cuts']})",
        fontsize=9, x=0.0, ha="left", y=1.04,
    )
    fig.text(
        0.0, -0.06,
        "All three vintages are closed-interval 30-day windows on the repaired ledger. "
        "The committed pre-repair freeze stays in Table 1 only.",
        fontsize=7, color=MUTED,
    )
    fig.tight_layout()
    return _save(fig, output_dir, "f5_preregistered_scorecard")


def figure_f6(plt, extract: dict, output_dir: Path) -> list[str]:
    """Committee funnel: consensus mix + realized outcomes by verdict."""
    mod = extract["moderation"]
    counts = mod["counts"]
    labels = ["APPROVED", "CAUTION", "BLOCKED"]
    fig, axes = plt.subplots(1, 2, figsize=(8.4, 3.4), gridspec_kw={"width_ratios": [1.1, 1.3]})

    vals = [counts[k] for k in labels]
    colours = [INK, MUTED, LOSS]
    axes[0].bar(labels, vals, color=colours, width=0.6)
    for i, v in enumerate(vals):
        axes[0].annotate(f"{v:,}", (i, v), textcoords="offset points", xytext=(0, 4), ha="center", fontsize=8)
    axes[0].set_ylabel("Decisions (last consensus / cycle×ticker)")
    axes[0].set_title(
        f"Filter rate: {mod['blocked_rate']*100:.1f}% blocked\n"
        f"(APPROVED+CAUTION = {mod['approval_rate_approved_plus_caution']*100:.1f}%)",
        fontsize=8, loc="left",
    )
    axes[0].grid(axis="y", color=RULE, lw=0.5)
    axes[0].set_axisbelow(True)

    joined = mod["realized_unique_buys_joined_6h"]
    rates = [joined[k]["win_rate"] * 100 for k in labels]
    ns = [joined[k]["n"] for k in labels]
    axes[1].bar(labels, rates, color=colours, width=0.6)
    axes[1].axhline(50, color=MUTED, ls="--", lw=1.0)
    for i, (r, n) in enumerate(zip(rates, ns)):
        axes[1].annotate(f"{r:.1f}%\nn={n}", (i, r + 1.2), ha="center", fontsize=7.5)
    axes[1].set_ylabel("Realized win rate (%)")
    axes[1].set_ylim(0, 70)
    axes[1].set_title("Realized unique buys joined ±6h\nCAUTION ≈ APPROVED; BLOCKED n=2", fontsize=8, loc="left")
    axes[1].grid(axis="y", color=RULE, lw=0.5)
    axes[1].set_axisbelow(True)

    fig.suptitle("A priced filter that filters ~4%", fontsize=9, x=0.0, ha="left", y=1.02)
    fig.text(
        0.0, -0.08,
        "Left: last non-null consensus per cycle×ticker to 23 Aug (n=1,659). "
        "Right: unique closed buys joined to nearest consensus within 6 hours. Exploratory until the pre-registered ablation.",
        fontsize=7, color=MUTED,
    )
    fig.tight_layout()
    return _save(fig, output_dir, "f6_committee_funnel")


def figure_f7(plt, extract: dict, output_dir: Path) -> list[str]:
    """Cost hurdle vs capital, using realized annualized API spend."""
    costs = extract["costs"]
    annual = costs["annualized_gbp"]
    capital_now = costs["capital_gbp_23aug"]
    capitals = [5_000, 8_586, 10_000, 25_000, 50_000, 100_000, 200_000]
    pct_realized = [100 * annual / c for c in capitals]
    lo, hi = costs["legacy_projection_gbp_per_year"]
    pct_lo = [100 * lo / c for c in capitals]
    pct_hi = [100 * hi / c for c in capitals]

    fig, ax = plt.subplots(figsize=(6.8, 3.5))
    ax.fill_between(capitals, pct_lo, pct_hi, color=FILL, zorder=1, label="v1 projection £500–750/yr")
    ax.plot(capitals, pct_realized, "-o", color=INK, lw=1.5, ms=5, zorder=3, label=f"realized API £{annual:.0f}/yr")
    ax.axhline(1, color=MUTED, ls="--", lw=1.0)
    ax.annotate("1% of capital", (210_000, 1.15), fontsize=7.5, color=MUTED, ha="right")
    ax.plot([capital_now], [100 * annual / capital_now], "o", color=LOSS, ms=8, zorder=4)
    ax.annotate(
        f"this book £{capital_now:,.0f}\n{100 * annual / capital_now:.1f}%/yr API",
        (capital_now, 100 * annual / capital_now),
        textcoords="offset points", xytext=(12, 8), fontsize=7.5, color=LOSS,
    )
    ax.set_xscale("log")
    ax.set_xticks([c for c in capitals if c != 10000])
    ax.set_xticklabels(["£5k", "£8.6k", "£25k", "£50k", "£100k", "£200k"], fontsize=7.5)
    ax.set_ylabel("Annual LLM API cost as % of capital")
    ax.set_ylim(0, 16)
    ax.set_title(
        f"Realized API drag is {costs['api_cost_pct_of_capital']*100:.1f}%/yr at current capital\n"
        f"Strategy-family share of spend: {costs['strategy_like_share']*100:.0f}%",
        fontsize=9, loc="left",
    )
    ax.legend(frameon=False, fontsize=7.5, loc="upper right")
    ax.grid(axis="y", color=RULE, lw=0.5)
    ax.set_axisbelow(True)
    fig.text(
        0.0, -0.07,
        "API costs from cost_logs (settled rows) 3 Mar–23 Aug 2026, annualized. "
        "Bid–ask spread 1–2%/yr remains a projection and is not in this figure.",
        fontsize=7, color=MUTED,
    )
    return _save(fig, output_dir, "f7_cost_hurdle")



def _load_power_module():
    """Import src/learning/evaluation/power.py directly.

    Bypasses the evaluation package __init__, which pulls pandas. power.py is
    pure stdlib, so the paper pipeline keeps its matplotlib-only dependency
    while the MDE math stays single-sourced in US-11.3.
    """
    import importlib.util
    import sys

    path = REPO_ROOT / "src" / "learning" / "evaluation" / "power.py"
    spec = importlib.util.spec_from_file_location("_zi_power", path)
    module = importlib.util.module_from_spec(spec)
    # Register before exec: the module's dataclasses resolve their own
    # __module__ through sys.modules.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def write_numbers_tex(freeze: dict, review: dict, extract: dict, output_dir: Path) -> str:
    m = review["metrics_30d_2026-08-23"]
    hold = review["hold_significance_all_time"]
    coin = review["llm_vs_coin"]
    w9 = extract["windows_30d_closed_interval"]["2026-08-09"]
    w23 = extract["windows_30d_closed_interval"]["2026-08-23"]
    excl = extract["exclusion_flow"]
    costs = extract["costs"]
    mod = extract["moderation"]
    eq = extract["entry_quality"]
    ht = extract["hold_time"]
    freeze_lo, freeze_hi = wilson(freeze["wins"], freeze["closed_trades"])
    aug9_lo, aug9_hi = wilson(w9["wins"], w9["closed_trades"])
    aug23_lo, aug23_hi = wilson(w23["wins"], w23["closed_trades"])
    all_n = eq["all_time_realized_rows"]["n"]
    all_wins = eq["all_time_realized_rows"]["wins"]
    all_lo, all_hi = wilson(all_wins, all_n)
    pg = eq["post_guardrail_sell_on_or_after_2026-07-12"]
    pg_lo, pg_hi = wilson(pg["wins"], pg["n"])
    macros = {
        "FreezeClosed": freeze["closed_trades"],
        "FreezeWins": freeze["wins"],
        "FreezeLosses": freeze["losses"],
        "FreezeWinRate": f"{freeze['win_rate_pct']:.1f}",
        "FreezeWinLo": f"{freeze_lo*100:.1f}",
        "FreezeWinHi": f"{freeze_hi*100:.1f}",
        "FreezePnl": f"{freeze['total_pnl_gbp']:.2f}",
        "FreezeExpectancy": f"{freeze['expectancy_gbp']:.2f}",
        "FreezeBigWinner": f"{freeze['big_winner_hit_rate']*100:.1f}",
        "FreezeBigLoser": f"{freeze['big_loser_rate']*100:.1f}",
        "FreezeNinetyClosed": freeze["window_90d"]["closed_trades"],
        "FreezeNinetyExpectancy": f"{freeze['window_90d']['expectancy_gbp']:.2f}",
        "AugNineClosed": w9["closed_trades"],
        "AugNineWins": w9["wins"],
        "AugNineWinRate": f"{w9['win_rate_pct']:.1f}",
        "AugNineWinLo": f"{aug9_lo*100:.1f}",
        "AugNineWinHi": f"{aug9_hi*100:.1f}",
        "AugNinePnl": f"{w9['total_pnl_gbp']:.2f}",
        "AugNineExpectancy": f"{w9['expectancy_gbp']:.2f}",
        "AugNineBigWinner": f"{w9['big_winner_hit_rate']*100:.1f}",
        "AugNineBigLoser": f"{w9['big_loser_rate']*100:.1f}",
        "AugClosed": m["closed_trades"],
        "AugWins": w23["wins"],
        "AugWinRate": f"{m['win_rate_pct']:.1f}",
        "AugWinLo": f"{aug23_lo*100:.1f}",
        "AugWinHi": f"{aug23_hi*100:.1f}",
        "AugPnl": f"{m['total_pnl_gbp']:.2f}",
        "AugExpectancy": f"{m['expectancy_gbp']:.2f}",
        "AugBigWinner": f"{w23['big_winner_hit_rate']*100:.1f}",
        "AugBigLoser": f"{m['big_loser_rate']*100:.1f}",
        "AugShallowCuts": m["early_shallow_loss_cuts"],
        "ChecklistAugNine": w9["checklist_pass_count"],
        "ChecklistAugTwentyThree": w23["checklist_pass_count"],
        "AllTimeCloses": hold["n"],
        "HoldOddsRatio": f"{hold['fisher_or']:.2f}",
        "HoldFisherP": r"1.4 \times 10^{-8}",
        "EntryWins": all_wins,
        "EntryWinRate": f"{coin['all_time_win_rate']*100:.1f}",
        "EntryWinLo": f"{all_lo*100:.1f}",
        "EntryWinHi": f"{all_hi*100:.1f}",
        "EntryBinomP": r"5.4 \times 10^{-5}",
        "PostGuardrailWinLo": f"{pg_lo*100:.1f}",
        "PostGuardrailWinHi": f"{pg_hi*100:.1f}",
        "BreakEvenWinRate": f"{coin['breakeven_win_rate_at_payoff']*100:.0f}",
        "PostGuardrailWinRate": f"{eq['post_guardrail_sell_on_or_after_2026-07-12']['win_rate']*100:.1f}",
        "PostGuardrailN": eq["post_guardrail_sell_on_or_after_2026-07-12"]["n"],
        "PostGuardrailP": f"{eq['post_guardrail_sell_on_or_after_2026-07-12']['binom_p_vs_50']:.2f}",
        "RawOutcomes": excl["steps"][0]["n"],
        "UniqueBuys": excl["steps"][2]["n"],
        "DecisionLinked": excl["steps"][3]["n"],
        "ApprovalRate": f"{mod['approval_rate_approved_plus_caution']*100:.1f}",
        "ModerationN": mod["decisions_with_consensus"],
        "ApprovedN": mod["counts"]["APPROVED"],
        "CautionN": mod["counts"]["CAUTION"],
        "BlockedN": mod["counts"]["BLOCKED"],
        "TotalCostGbp": f"{costs['total_gbp']:.2f}",
        "CostSpanDays": costs["span_days"],
        "RiskRuleCount": extract["config"]["risk_rule_count"],
        "AnnualApiGbp": f"{costs['annualized_gbp']:.0f}",
        "CapitalGbp": f"{costs['capital_gbp_23aug']:.0f}",
        "ApiPctCapital": f"{costs['api_cost_pct_of_capital']*100:.1f}",
        "StrategySpendShare": f"{costs['strategy_like_share']*100:.0f}",
        "HoldGeTwelveWin": f"{ht['ge12d']['win_rate']*100:.1f}",
        "HoldLtTwelveWin": f"{ht['lt12d']['win_rate']*100:.1f}",
        "RLadderScore": extract["r_ladder_self_score"]["score"],
        "GainRealizationPnl": f"{extract['exit_channels_30d_2026-08-23']['gain_realization']['pnl_gbp']:.0f}",
        "GainRealizationN": extract["exit_channels_30d_2026-08-23"]["gain_realization"]["n"],
        "SlowBleedPnl": f"{extract['exit_channels_30d_2026-08-23']['slow_bleed']['pnl_gbp']:.0f}",
        "SlowBleedN": extract["exit_channels_30d_2026-08-23"]["slow_bleed"]["n"],
        "StopPnl": f"{extract['exit_channels_30d_2026-08-23']['unattributed_broker_stop']['pnl_gbp']:.0f}",
        "StopN": extract["exit_channels_30d_2026-08-23"]["unattributed_broker_stop"]["n"],
        "HardExitPnl": f"{extract['exit_channels_30d_2026-08-23']['hard_exit_unlabelled']['pnl_gbp']:.0f}",
        "HardExitN": extract["exit_channels_30d_2026-08-23"]["hard_exit_unlabelled"]["n"],
    }

    # Freeze replayed on the repaired ledger. Table 1's third column: the
    # committed freeze predates the 21 Jul FIFO repair, so comparing it with a
    # post-repair window crosses two ledgers. See docs §3.2.
    replay = extract["freeze_reconstruction"]["replay_30d_ending_2026-07-11_on_repaired_ledger"]
    replay_wins = round(replay["win_rate_pct"] / 100 * replay["closed_trades"])
    replay_lo, replay_hi = wilson(replay_wins, replay["closed_trades"])
    macros.update(
        {
            "ReplayClosed": replay["closed_trades"],
            "ReplayWins": replay_wins,
            "ReplayWinRate": f"{replay['win_rate_pct']:.1f}",
            "ReplayWinLo": f"{replay_lo*100:.1f}",
            "ReplayWinHi": f"{replay_hi*100:.1f}",
            "ReplayPnl": f"{replay['total_pnl_gbp']:.2f}",
            "ReplayExpectancy": f"{replay['expectancy_gbp']:.2f}",
            "ReplayBigWinner": f"{replay['big_winner_hit_rate']*100:.1f}",
            "ReplayBigLoser": f"{replay['big_loser_rate']*100:.1f}",
            "ReplayShallowCuts": replay["early_shallow_loss_cuts"],
            "ReplayVsAugFisherP": f"{fisher_exact_2x2(replay_wins, replay['closed_trades'] - replay_wins, w23['wins'], w23['closed_trades'] - w23['wins']):.3f}",
        }
    )

    replay_bw = round(replay["big_winner_hit_rate"] * replay["closed_trades"])
    aug_bw = round(w23["big_winner_hit_rate"] * w23["closed_trades"])
    n_replay = int(replay["closed_trades"])
    n_aug = int(w23["closed_trades"])
    p_pool = (replay_wins + w23["wins"]) / (n_replay + n_aug)

    # US-11.3 power calibration, single-sourced from src/learning/evaluation/power.py.
    power = _load_power_module()
    gate_n = excl["steps"][3]["n"]
    macros.update(
        {
            "PowerAlpha": f"{power.ALPHA:.2f}",
            "PowerLevel": f"{power.POWER:.2f}",
            "PowerTargetPp": f"{power.TARGET_IMPROVEMENT_PP:.0f}",
            "PowerPrior": f"{power.DEFAULT_BIG_LOSER_RATE:.2f}",
            "MdeAtTwoHundred": f"{power.proportion_mde(power.DEFAULT_BIG_LOSER_RATE, 200)*100:.2f}",
            "MdeAtGateN": f"{power.proportion_mde(power.DEFAULT_BIG_LOSER_RATE, gate_n)*100:.2f}",
            "PoweredFloor": power.proportion_n_for_mde(power.DEFAULT_BIG_LOSER_RATE),
            "ReplayVsAugWinMdePp": f"{two_sample_proportion_mde(p_pool, n_replay, n_aug, power.Z_SUM)*100:.1f}",
            "ReplayVsAugBigWinnerFisherP": f"{fisher_exact_2x2(replay_bw, n_replay - replay_bw, aug_bw, n_aug - aug_bw):.3f}",
        }
    )
    # Sign-free twins for prose that renders its own minus, e.g. "$-$\gbp...".
    for key in ("FreezeExpectancy", "ReplayExpectancy", "AugExpectancy",
                "AugNineExpectancy", "FreezePnl", "ReplayPnl", "AugPnl"):
        macros[f"{key}Abs"] = str(macros[key]).lstrip("-")

    lines = [
        "% GENERATED by scripts/paper_figures.py -- do not edit by hand.",
        f"% Sources: {FREEZE_JSON.name}, {REVIEW_JSON.name}, fixtures/dev/paper/extract.json",
        "",
    ]
    lines += [f"\\newcommand{{\\zi{k}}}{{{v}}}" for k, v in macros.items()]
    path = output_dir / "numbers.tex"
    path.write_text("\n".join(lines) + "\n")
    return _display_path(path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Render paper figures from committed fixtures")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPO_ROOT / "papers" / "arxiv" / "figures",
        help="Directory for generated figures and numbers.tex",
    )
    args = parser.parse_args()
    args.output_dir = args.output_dir.resolve()

    for path in (FREEZE_JSON, REVIEW_JSON, EXTRACT_JSON):
        if not path.exists():
            print(f"missing fixture: {path}", file=sys.stderr)
            return 1

    freeze = json.loads(FREEZE_JSON.read_text())
    review = json.loads(REVIEW_JSON.read_text())
    extract = json.loads(EXTRACT_JSON.read_text())

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    _style(plt)
    args.output_dir.mkdir(parents=True, exist_ok=True)

    written: list[str] = []
    written += figure_f0(plt, extract, args.output_dir)
    written += figure_f1(plt, extract, args.output_dir)
    written += figure_f2(plt, extract, args.output_dir)
    written += figure_f3(plt, freeze, review, extract, args.output_dir)
    written += figure_f4(plt, review, extract, args.output_dir)
    written += figure_f5(plt, freeze, review, extract, args.output_dir)
    written += figure_f6(plt, extract, args.output_dir)
    written += figure_f7(plt, extract, args.output_dir)
    written.append(write_numbers_tex(freeze, review, extract, args.output_dir))

    for path in written:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
