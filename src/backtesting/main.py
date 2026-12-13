"""CLI entrypoint for backtest runs and result export."""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import click
import pandas as pd

from src.backtesting.coverage import assemble_bar_frames, build_coverage_report, coverage_ratios, symbols_from_frames
from src.backtesting.engine import BacktestEngine
from src.backtesting.eodhd import load_confirmed_caches
from src.backtesting.evidence import assert_no_supplied_scenarios, evidence_record, run_evidence
from src.backtesting.identity import IdentityMap, load_identity
from src.backtesting.io import fetch_bars_yfinance, generate_synthetic_bars, load_bars, load_benchmark, warmup_origin
from src.backtesting.leavers import load_leavers, to_confirm_rows
from src.backtesting.promotion_report import write_promotion_report
from src.backtesting.sic import SIC_PATH, industry_labels, label_on, load_sic_table, reference_appendix, sic_sha256
from src.backtesting.store import (
    load_fx_table,
    load_sp500_membership,
    members_in_window,
    missing_member_industries,
    require_point_in_time,
)
from src.backtesting.walk_forward import aggregate_fold_metrics, make_yearly_splits, run_walk_forward
from src.utils.logger import get_logger

logger = get_logger("backtesting.main")


def coverage_report(membership, identity, fx, *, start, end, data_dir: Path, sma_days: int, industry_on: Callable[[str, date], str] | None = None) -> dict[str, Any]:
    """Rankable coverage from confirmed caches. No strategy and no performance figure."""
    frames = load_confirmed_caches(identity, data_dir, warmup_origin(datetime(start.year, start.month, start.day)), datetime(end.year, end.month, end.day))
    assembled = assemble_bar_frames(frames, identity)
    symbols = symbols_from_frames(assembled, sma_days=sma_days)
    report = build_coverage_report(
        membership=membership,
        symbols=symbols,
        identity=identity,
        start=start,
        end=end,
        fx=fx,
        industry_on=industry_on,
    )
    origin = warmup_origin(datetime(start.year, start.month, start.day)).date()
    in_scope = members_in_window(membership, start=origin, end=end)
    sic_rows = load_sic_table()
    identity_pending = [
        {"ticker": row.ticker, "valid_from": row.valid_from.isoformat(), "source": row.source, "status": row.status}
        for row in identity.rows
        if row.status != "confirmed" or row.source == "to_confirm"
    ]
    report.update(
        reference_appendix(
            identity_rows=identity_pending,
            leaver_rows=to_confirm_rows(load_leavers()),
            sic_rows=sic_rows,
            in_scope=in_scope,
            digest=sic_sha256(SIC_PATH),
        )
    )
    forbidden = {"cagr", "cagr_pct", "max_drawdown_pct", "sharpe", "total_return", "return_pct"}
    if forbidden & set(_flatten_keys(report)):
        raise RuntimeError("Coverage report must not carry a performance figure")
    return report


def _flatten_keys(value: object) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            found.add(str(key))
            found |= _flatten_keys(item)
    elif isinstance(value, list):
        for item in value:
            found |= _flatten_keys(item)
    return found


def _load_config(config_path: Path) -> dict:
    import yaml
    with open(config_path) as f:
        return yaml.safe_load(f) or {}


@click.command()
@click.option("--config", "config_path", type=click.Path(path_type=Path), default=None, help="Path to backtest config YAML")
@click.option("--seed", type=int, default=None, help="Random seed (overrides config)")
@click.option("--synthetic", is_flag=True, help="Use synthetic data for a quick run")
@click.option("--output-dir", type=click.Path(path_type=Path), default=None, help="Results directory (default: backtests/results/<timestamp>)")
@click.option("--walk-forward", is_flag=True, help="Run walk-forward validation over multiple folds")
@click.option("--scenario", type=str, default=None, help="Scenario name: bull, bear, or sideways (uses backtests/scenarios/<name>.yaml)")
@click.option("--coverage-only", is_flag=True, help="Rankable coverage report only. Does not run the strategy or emit a performance figure.")
@click.option("--evidence", is_flag=True, help="Primary window, three scenarios, yearly folds, and the sensitivity grid.")
def main(
    config_path: Path | None,
    seed: int | None,
    synthetic: bool,
    output_dir: Path | None,
    walk_forward: bool,
    scenario: str | None,
    coverage_only: bool,
    evidence: bool,
) -> None:
    """Run backtest and write results.json, trades.csv, equity_curve.csv, run_metadata.json."""
    base_dir = Path(__file__).resolve().parent.parent.parent
    config: dict = {}
    if scenario:
        scenario_path = base_dir / "backtests" / "scenarios" / f"{scenario}.yaml"
        if scenario_path.exists():
            config_path = scenario_path
    if config_path and config_path.exists():
        config = _load_config(config_path)
    if not config and (base_dir / "backtests" / "rules_arm.yaml").exists():
        config = _load_config(base_dir / "backtests" / "rules_arm.yaml")

    from src.backtesting.runner import engine_config

    if config.get("policy") == "rules" or config.get("universe") == "point_in_time":
        config = engine_config(config)
    try:
        assert_no_supplied_scenarios(config)
    except ValueError as exc:
        click.echo(str(exc))
        raise SystemExit(2) from exc
    if seed is not None:
        config["seed"] = seed
    if "seed" not in config:
        config["seed"] = 42

    point_in_time = config.get("universe") == "point_in_time"
    industry_on = None
    tickers = list(config.get("tickers") or ([] if point_in_time else ["AAPL", "MSFT", "SPY"]))
    if synthetic and not tickers:
        tickers = ["AAPL", "MSFT", "SPY"]
    start_str = config.get("start_date")
    end_str = config.get("end_date")
    if not start_str or not end_str:
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=365 * 2)
        start_str = start.strftime("%Y-%m-%d")
        end_str = end.strftime("%Y-%m-%d")
    start = datetime.fromisoformat(start_str.replace("Z", "+00:00")) if "T" in start_str else datetime.strptime(start_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    end = datetime.fromisoformat(end_str.replace("Z", "+00:00")) if "T" in end_str else datetime.strptime(end_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)

    if evidence and (coverage_only or synthetic or not point_in_time):
        click.echo("The evidence run is the point-in-time strategy, not coverage-only or synthetic.")
        raise SystemExit(2)
    if synthetic and coverage_only:
        click.echo("Coverage-only mode does not run on synthetic bars.")
        raise SystemExit(2)
    if synthetic:
        # A smoke test. It is not a point-in-time evidence run, and it starts in cash.
        config["universe"] = "synthetic"
        point_in_time = False
        origin = warmup_origin(start)
        bars = {}
        for t in tickers:
            bars[t] = generate_synthetic_bars(t, pd.Timestamp(origin), pd.Timestamp(end), seed=config["seed"])
        benchmark = bars.get("SPY", pd.DataFrame())
        if not benchmark.empty:
            benchmark = benchmark.set_index("date")["close"]
        else:
            benchmark = None
        membership = None
        fx = None
        identity = None
    else:
        from src.data.database import get_session

        identity = load_identity()
        data_dir = base_dir / "data" / "backtest"
        session = get_session()
        try:
            if point_in_time:
                membership = load_sp500_membership(session)
                fx = load_fx_table(session)
                benchmark = load_benchmark("^SP500TR", warmup_origin(start), end, data_dir=data_dir)
                require_point_in_time(
                    membership,
                    fx,
                    benchmark_present=benchmark is not None,
                    coverage_only=coverage_only,
                )
                sic_rows = load_sic_table()
                industries = industry_labels(sic_rows)

                def industry_on(ticker: str, day: date) -> str:
                    return label_on(sic_rows, ticker, day)

                if coverage_only:
                    report = coverage_report(
                        membership,
                        identity,
                        fx,
                        start=start.date(),
                        end=end.date(),
                        data_dir=data_dir,
                        sma_days=int(config.get("trend_break_days", 200)),
                        industry_on=industry_on,
                    )
                    click.echo(json.dumps(report, indent=2))
                    return
                config["industries"] = industries
                currencies = dict(config.get("currencies") or {})
                for span in membership.spans:
                    currencies.setdefault(span.ticker, "USD")
                config["currencies"] = currencies
                config["require_currency"] = True
                bars = load_confirmed_caches(identity, data_dir, warmup_origin(start), end)
            else:
                if coverage_only:
                    click.echo("Coverage-only mode is the point-in-time Rules run.")
                    raise SystemExit(2)
                if not config.get("currencies") or not config.get("industries"):
                    click.echo(
                        "A non-synthetic rules run needs a currency and an industry for every name. "
                        "Without them the book stays in cash and the result is not evidence."
                    )
                    raise SystemExit(2)
                config["require_currency"] = True
                membership = None
                fx = None
                identity = None
                bars = load_bars(tickers, start, end)
                if not bars:
                    click.echo("No CSV data in data/backtest/; fetching from yfinance...")
                    bars = fetch_bars_yfinance(tickers, start, end)
                    if bars:
                        data_dir.mkdir(parents=True, exist_ok=True)
                        for t, df in bars.items():
                            path = data_dir / f"{t.replace(' ', '_')}.csv"
                            df.to_csv(path, index=False)
                            click.echo(f"Cached {t} to {path}")
                benchmark = bars.get("SPY", pd.DataFrame())
                if not benchmark.empty:
                    benchmark = benchmark.set_index("date")["close"]
                else:
                    benchmark = load_benchmark("SPY", start, end)
        finally:
            session.close()

    if not bars:
        click.echo("No bar data loaded. Use --synthetic for a quick test, or ensure data/backtest/<TICKER>.csv exists.")
        raise SystemExit(1)

    if output_dir is None:
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        output_dir = base_dir / "backtests" / "results" / ts
    output_dir = Path(output_dir)

    if evidence:
        scenario_configs = []
        for name in ("bull", "bear", "sideways"):
            scenario_path = base_dir / "backtests" / "scenarios" / f"{name}.yaml"
            scenario_configs.append((name, engine_config(_load_config(scenario_path))))
        bench = benchmark if isinstance(benchmark, pd.Series) else None

        def run_window(window: dict) -> dict:
            window_start = datetime.strptime(str(window["start_date"])[:10], "%Y-%m-%d").date()
            window_end = datetime.strptime(str(window["end_date"])[:10], "%Y-%m-%d").date()
            return BacktestEngine(window, seed=window.get("seed", config["seed"])).run(
                bars,
                benchmark=bench,
                currencies=config.get("currencies"),
                industries=config.get("industries"),
                membership=membership,
                fx=fx,
                identity=identity,
                industry_on=industry_on,
                start=window_start,
                end=window_end,
            )

        def run_folds(window: dict) -> list:
            return run_walk_forward(
                window,
                list(bars),
                make_yearly_splits(str(window["start_date"])[:10], str(window["end_date"])[:10]),
                bars_cache=bars,
                membership=membership,
                fx=fx,
                benchmark=bench,
                identity=identity,
                industry_on=industry_on,
            )

        report = coverage_report(
            membership,
            identity,
            fx,
            start=start.date(),
            end=end.date(),
            data_dir=data_dir,
            sma_days=int(config.get("trend_break_days", 200)),
            industry_on=industry_on,
        )
        windows, fold_ratios = coverage_ratios(report)
        outcome = run_evidence(
            config,
            scenario_configs,
            run_window=run_window,
            run_folds=run_folds,
            coverage_ratio=report["overall"]["coverage_ratio"],
            window_coverage=windows,
            fold_coverage=fold_ratios,
            failure_bars={
                ticker: str(block.get("bars"))
                for ticker, block in report["failures"].items()
            },
        )
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "evidence.json").write_text(json.dumps(evidence_record(outcome), indent=2))
        click.echo(f"Evidence record written to {output_dir / 'evidence.json'}")
        click.echo(json.dumps(outcome["gate"], indent=2))
        return

    if walk_forward:
        splits = make_yearly_splits(start_str, end_str)
        fold_results = run_walk_forward(
            config,
            list(bars),
            splits,
            bars_cache=bars,
            membership=membership,
            fx=fx,
            benchmark=benchmark if isinstance(benchmark, pd.Series) else None,
            identity=identity,
            industry_on=industry_on,
        )
        if not fold_results:
            click.echo("Walk-forward produced no results.")
            raise SystemExit(1)
        agg = aggregate_fold_metrics(fold_results)
        recommendation = write_promotion_report(
            agg,
            fold_results,
            output_dir / "promotion_report.md",
        )
        (output_dir / "walk_forward_results.json").write_text(
            json.dumps({"aggregate": agg, "folds": fold_results}, indent=2),
        )
        click.echo(f"Walk-forward results and promotion report written to {output_dir}")
        click.echo(f"Recommendation: {recommendation}")
        click.echo(json.dumps(agg, indent=2))
        return

    engine = BacktestEngine(config, seed=config["seed"])
    result = engine.run(
        bars,
        benchmark=benchmark if isinstance(benchmark, pd.Series) else None,
        currencies=config.get("currencies"),
        industries=config.get("industries"),
        membership=membership,
        fx=fx,
        identity=identity,
        industry_on=industry_on,
        start=start.date(),
        end=end.date(),
    )

    if "error" in result:
        click.echo(json.dumps(result, indent=2))
        raise SystemExit(1)

    engine.export_artifacts(result, output_dir)

    click.echo(f"Results written to {output_dir}")
    click.echo(json.dumps(result.get("metrics", {}), indent=2))


if __name__ == "__main__":
    main()
