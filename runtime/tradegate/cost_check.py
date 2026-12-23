"""Cost-sensitivity check — does the validated edge survive real costs?

Re-runs the existing backtest harness on real daily bars at several
transaction-cost levels (default 5, 10, 20 bps per traded dollar —
commission + slippage combined) and prints a per-strategy table. Both
strategies charge ``cost_bps`` on every traded dollar inside
``run_rotation`` / ``run_dipbuy`` — no special-cased math here.

"Survives" is defined honestly, not generously: ``roi > 0`` at the cost
level. Whether it still beats buy-and-hold is reported separately so a
positive-but-losing-to-the-index edge is visible, not hidden.

CLI: ``python -m runtime.tradegate cost-check [--capital 1000]
      [--costs 5,10,20]``
Exit code 1 when data can't be fetched or the edge fails at 20bps, so CI
can gate on it.
"""

from __future__ import annotations

import json
import math
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from .daily_feed import fetch_bars
from .dipbuy import DipConfig, run_dipbuy
from .rotation import RotationConfig, buy_and_hold, run_rotation
from .rotation_paper import UNIVERSE as ROTATION_UNIVERSE

OUT_DIR = Path("data/tradegate/truth")
DEFAULT_COSTS = (5.0, 10.0, 20.0)


def _bars(symbol: str, range_: str = "2y") -> list[dict]:
    return [{"date": datetime.fromtimestamp(b.ts, timezone.utc).date().isoformat(),
             "open": b.open, "high": b.high, "low": b.low, "close": b.close}
            for b in fetch_bars(symbol, range_)]


def _validated_bars(rows, min_bars, as_of=None, max_data_age_days=5):
    if not isinstance(rows, list) or len(rows) < min_bars:
        raise ValueError(f"need at least {min_bars} chronological bars")
    previous = None
    for row in rows:
        stamp = date.fromisoformat(row["date"])
        if row["date"] != stamp.isoformat():
            raise ValueError("bar date must be YYYY-MM-DD")
        if previous is not None and stamp <= previous:
            raise ValueError("duplicate or unordered bar date")
        prices = [row[k] for k in ("open", "high", "low", "close")]
        if any(type(v) not in (float, int) or not math.isfinite(v) or v <= 0 for v in prices):
            raise ValueError("missing/nonfinite/invalid OHLC price")
        op, hi, lo, close = prices
        if not lo <= min(op, close) <= max(op, close) <= hi:
            raise ValueError("inconsistent OHLC range")
        previous = stamp
    if as_of is not None and not 0 <= (as_of - previous).days <= max_data_age_days:
        raise ValueError("last observation stale or future-dated")
    return rows


def run_cost_check(capital: float = 1000.0,
                   costs: tuple[float, ...] = DEFAULT_COSTS,
                   bars_fn=_bars, as_of: date | None = None,
                   start: str | None = None, end: str | None = None) -> dict:
    """Require both complete strategy universes and aligned histories.

    Historical fixtures may omit as_of; CLI passes the current UTC date.
    A complete positive simulation is not a live profit claim.
    """
    if not math.isfinite(capital) or capital <= 0:
        raise ValueError("capital must be finite and positive")
    if (not costs or any(not math.isfinite(c) or c < 0 or c >= 10000 for c in costs)
            or len(set(costs)) != len(costs) or len({f"{c:g}" for c in costs}) != len(costs)):
        raise ValueError("cost scenarios must be finite, distinct and in [0,10000)")
    if (start is None) != (end is None):
        raise ValueError("fixed evaluation requires both start and end")
    if start is not None and date.fromisoformat(start) >= date.fromisoformat(end):
        raise ValueError("evaluation window must be chronological")
    report: dict = {"evaluation_window": {"start": start, "end": end,
                    "type": "fixed_window" if start is not None else "full_history_unverified_holdout"},
                    "run_at": datetime.now(timezone.utc).isoformat(),
                    "as_of": as_of.isoformat() if as_of else None,
                    "capital": capital, "strategies": {}, "errors": {}}
    rot_cfg, dip_cfg = RotationConfig(), DipConfig()
    configs = {
        "rotation": (ROTATION_UNIVERSE, max(rot_cfg.lookback + 2, rot_cfg.sma + 2,
                                            rot_cfg.vol_window + 2)),
        "dipbuy": (dip_cfg.universe, max(dip_cfg.trend_sma + 2, dip_cfg.rsi_period + 2)),
    }
    # Fetch each symbol at most once; overlapping strategies use the same data.
    raw, failures = {}, {}
    for symbol in sorted(set(ROTATION_UNIVERSE) | set(dip_cfg.universe)):
        try:
            raw[symbol] = bars_fn(symbol)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            failures[symbol] = str(exc)[:200]

    for name, (universe, min_bars) in configs.items():
        hist, errors = {}, {}
        for symbol in universe:
            try:
                if symbol in failures:
                    raise ValueError(failures[symbol])
                hist[symbol] = _validated_bars(raw[symbol], min_bars, as_of)
            except (ValueError, KeyError, TypeError, OverflowError) as exc:
                errors[symbol] = str(exc)[:200]
        # US-listed instruments are expected to cover the same sessions.
        # Being stricter than the simulation is intentional: do not hide
        # missing sessions or silently use another asset's date window.
        if hist:
            date_sequences = {tuple(b["date"] for b in rows) for rows in hist.values()}
            if len(date_sequences) != 1:
                errors["calendar"] = "universe date sequences differ"
        report["errors"][name] = errors
        if errors or len(hist) != len(universe):
            report["strategies"][name] = {"status": "INCOMPLETE",
                "expected_symbols": list(universe), "available_symbols": sorted(hist),
                "by_cost_bps": {}}
            continue
        dates = [b["date"] for b in next(iter(hist.values()))]
        trading = [d for d in dates if (start is None or d >= start) and (end is None or d <= end)]
        if (len(trading) < 2 or (start is not None and
                (dates[0] > start or dates[-1] < end or sum(d < start for d in dates) < min_bars - 2))):
            errors["window"] = "fixed window lacks prior indicator history or complete dates"
            report["strategies"][name] = {"status": "INCOMPLETE", "by_cost_bps": {}}
            continue
        first, last = trading[0], trading[-1]
        rows = {}
        try:
            for c in costs:
                if name == "rotation":
                    cfg = RotationConfig(**{**rot_cfg.to_dict(), "cost_bps": c})
                    m = run_rotation(hist, cfg, capital, start=start, end=end).metrics()
                else:
                    cfg = DipConfig(**{**dip_cfg.to_dict(), "cost_bps": c})
                    m = run_dipbuy(hist, cfg, capital, start=start, end=end).metrics()
                if not math.isfinite(m["roi"]):
                    raise ValueError("nonfinite model ROI")
                m["edge_survives"] = m["roi"] > 0
                rows[f"{c:g}"] = m
            strategy = {"status": "COMPLETE", "window": {"from": first, "to": last},
                        "by_cost_bps": rows}
            if name == "rotation":
                strategy["buy_hold_roi"] = buy_and_hold(hist, list(hist), first, last)
            report["strategies"][name] = strategy
        except (ArithmeticError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            errors["simulation"] = str(exc)[:200]
            report["strategies"][name] = {"status": "INCOMPLETE", "by_cost_bps": rows}

    complete = (set(report["strategies"]) == set(configs)
                and all(s["status"] == "COMPLETE" and set(s["by_cost_bps"]) == {f"{c:g}" for c in costs}
                        for s in report["strategies"].values()))
    report["coverage_complete"] = complete
    report["survives_at_max_cost"] = complete and all(
        s["by_cost_bps"][f"{max(costs):g}"]["edge_survives"]
        for s in report["strategies"].values())
    report["verdict"] = ("INCOMPLETE" if not complete else
                         "PASS" if report["survives_at_max_cost"] else "FAIL")
    return report


def _print_table(report: dict) -> None:
    for name, strat in report["strategies"].items():
        if strat["status"] != "COMPLETE":
            print(f"\n{name}: INCOMPLETE {report['errors'][name]}")
            continue
        print(f"\n{name}  window {strat['window']['from']} → {strat['window']['to']}"
              + (f"  buy&hold roi={strat['buy_hold_roi']:+.2%}"
                 if "buy_hold_roi" in strat else ""))
        print(f"  {'cost_bps':>9} {'roi':>9} {'sharpe':>7} {'max_dd':>7} "
              f"{'trades':>7} {'win_rate':>8} survives")
        for cost, m in strat["by_cost_bps"].items():
            print(f"  {cost:>9} {m['roi']:>+9.2%} {m['sharpe']:>7.2f} "
                  f"{m['max_drawdown']:>7.2%} {m.get('trades', m.get('round_trips', 0)):>7} "
                  f"{m['win_rate']:>8.2%} {'YES' if m['edge_survives'] else 'NO'}")
    print(f"\nverdict: {report['verdict']}")
    print(f"\nsurvives_at_max_cost: {report['survives_at_max_cost']}")


def main(argv: list[str]) -> None:
    cap = float(argv[argv.index("--capital") + 1]) if "--capital" in argv else 1000.0
    costs = DEFAULT_COSTS
    if "--costs" in argv:
        costs = tuple(float(c) for c in
                      argv[argv.index("--costs") + 1].split(","))
    start = argv[argv.index("--start") + 1] if "--start" in argv else None
    end = argv[argv.index("--end") + 1] if "--end" in argv else None
    report = run_cost_check(capital=cap, costs=costs, as_of=datetime.now(timezone.utc).date(),
                            start=start, end=end)
    _print_table(report)
    out = OUT_DIR / f"cost-check-{datetime.now(timezone.utc).date()}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2))
    print(f"\nreport → {out}")
    if not report["survives_at_max_cost"]:
        sys.exit(1)
