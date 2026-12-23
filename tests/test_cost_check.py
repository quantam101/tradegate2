from runtime.tradegate import cost_check as cc


def _series(sym, n, start=100.0, drift=0.001, start_day=0):
    bars, px = [], start
    for i in range(n):
        px *= 1 + drift
        d = f"2025-{1 + (start_day + i) // 28:02d}-{1 + (start_day + i) % 28:02d}"
        bars.append({"date": d, "open": px, "high": px * 1.01,
                     "low": px * 0.99, "close": px})
    return bars


def _bars_fn(hist):
    def fn(symbol, range_="2y"):
        if symbol not in hist:
            raise ValueError(f"no bars for {symbol}")
        return hist[symbol]
    return fn


def test_report_shape_and_monotonic_cost_impact():
    hist = {s: _series(s, 250, drift=0.002)
            for s in ["SPY", "QQQ", "IWM", "GLD", "TLT", "IBIT", "ETHA",
                      "FXE", "FXY", "UUP"]}
    report = cc.run_cost_check(costs=(0.0, 10.0, 20.0), bars_fn=_bars_fn(hist))
    assert "rotation" in report["strategies"]
    assert "dipbuy" in report["strategies"]
    assert "survives_at_max_cost" in report
    for strat in report["strategies"].values():
        rows = strat["by_cost_bps"]
        assert set(rows) == {"0", "10", "20"}
        for m in rows.values():
            assert {"roi", "sharpe", "max_drawdown", "win_rate",
                    "edge_survives"} <= set(m)
        # charging more can never help: end_value is non-increasing in cost
        assert (rows["0"]["end_value"] >= rows["10"]["end_value"]
                >= rows["20"]["end_value"])


def test_all_data_failing_reports_incomplete():
    def fn(symbol, range_="2y"):
        raise OSError("network down")

    report = cc.run_cost_check(bars_fn=fn)
    assert report["verdict"] == "INCOMPLETE"
    assert not report["survives_at_max_cost"]
    assert set(report["strategies"]) == {"rotation", "dipbuy"}
    assert all(s["status"] == "INCOMPLETE" for s in report["strategies"].values())
    assert all(report["errors"].values())


def _complete():
    return {s: _series(s, 250, drift=0.002) for s in cc.ROTATION_UNIVERSE}


def test_missing_universe_cannot_pass():
    hist = _complete()
    for missing in (["GLD"], ["SPY"], list(cc.ROTATION_UNIVERSE)):
        if len(missing) == len(hist):
            continue
        partial = {s: b for s, b in hist.items() if s not in missing}
        report = cc.run_cost_check(bars_fn=_bars_fn(partial))
        assert report["verdict"] == "INCOMPLETE"
        assert report["survives_at_max_cost"] is False


def test_empty_stale_unordered_and_misaligned_data_block():
    import copy
    from datetime import date
    for case in ("empty", "duplicate", "misaligned", "bad_price", "stale"):
        hist = copy.deepcopy(_complete())
        if case == "empty":
            hist["GLD"] = []
        elif case == "duplicate":
            hist["GLD"][10] = hist["GLD"][9]
        elif case == "misaligned":
            hist["GLD"].pop(10)
        elif case == "bad_price":
            hist["GLD"][10]["close"] = float("nan")
        report = cc.run_cost_check(bars_fn=_bars_fn(hist),
                                    as_of=date(2026, 1, 1) if case == "stale" else None)
        assert report["verdict"] == "INCOMPLETE", case
        assert not report["survives_at_max_cost"], case


def test_overlapping_symbols_once_and_fixed_evaluation_window():
    hist = _complete()
    calls = {}
    def bars(symbol):
        calls[symbol] = calls.get(symbol, 0) + 1
        return hist[symbol]
    dates = [r["date"] for r in hist["SPY"]]
    report = cc.run_cost_check(bars_fn=bars, start=dates[205], end=dates[245])
    assert all(n == 1 for n in calls.values())
    assert report["coverage_complete"]
    assert report["evaluation_window"]["type"] == "fixed_window"
    for s in report["strategies"].values():
        assert s["window"] == {"from": dates[205], "to": dates[245]}
    incomplete = cc.run_cost_check(bars_fn=bars, start=dates[10], end=dates[245])
    assert incomplete["verdict"] == "INCOMPLETE"


def test_positive_remaining_model_does_not_mask_missing_strategy(monkeypatch):
    from types import SimpleNamespace
    hist = _complete()
    del hist["GLD"]  # complete dipbuy model, incomplete rotation
    monkeypatch.setattr(cc, "run_dipbuy", lambda *a, **kw: SimpleNamespace(metrics=lambda: {"roi": 0.10}))
    report = cc.run_cost_check(bars_fn=_bars_fn(hist))
    assert report["strategies"]["dipbuy"]["by_cost_bps"]["20"]["edge_survives"]
    assert report["strategies"]["rotation"]["status"] == "INCOMPLETE"
    assert report["verdict"] == "INCOMPLETE"
    assert not report["survives_at_max_cost"]
