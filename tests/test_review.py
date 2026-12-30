import copy
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys

import pytest

from runtime.tradegate.review import evaluate, record_review, _canonical

AS_OF = "2026-12-23T12:00:00Z"


def packet():
    claims = {key: {"max_age_seconds": 3600, "min_independent_sources": 1}
              for key in ("instrument", "market", "trigger", "risk", "costs")}
    return {"proposal_id": "SYNTHETIC-001", "proposer": "fixture-author",
            "instrument": "DEMO", "venue": "FIXTURE", "currency": "USD",
            "timeframe": "daily", "holding_window": "fixture",
            "entry_rule": "synthetic close above level", "invalidation_rule": "synthetic stop",
            "exit_rule": "fixture rules", "policy_version": "TEST-1",
            "product": "cash_equity_long", "required_claims": claims,
            "market_checks": {k: "PASS" for k in ("session", "event_window", "liquidity", "spread")},
            "risk_checks": {k: "PASS" for k in ("thesis", "account_limits", "cost_assumptions")},
            "risk_reviewer": "fixture-risk-reviewer", "trigger": "MET",
            "entry": "100", "stop": "98", "quantity": "22",
            "roundtrip_fee_per_share": "0.10", "roundtrip_slippage_per_share": "0.10",
            "planned_loss_limit": "50", "position_value_cap": "2500",
            "evidence": [{"claim": key, "publisher": "fixture publisher",
                          "primary_url": "https://fixture.invalid/" + key,
                          "source_type": "primary", "checked_by": "fixture researcher",
                          "excerpt": "Synthetic observation: " + key,
                          "observed_at": "2026-12-23T11:45:00Z",
                          "retrieved_at": "2026-12-23T11:50:00Z",
                          "verdict": "SUPPORTED"} for key in claims]}


def test_valid_review_is_not_execution_authorization():
    r = evaluate(packet(), AS_OF)
    assert r["decision"] == "READY_TO_REVIEW"
    assert r["execution_authorized"] is False
    assert r["actual_pnl"] is None
    assert r["sizing"]["modeled_loss"] == "48.40"
    assert len(r["stages"]) == 6
    assert "NOT_INDEPENDENTLY_AUTHENTICATED" in r["evidence_status"]


@pytest.mark.parametrize("change,decision", [
    (lambda p: p["evidence"][0].update(observed_at="2026-12-22T11:45:00Z"), "BLOCKED"),
    (lambda p: p["evidence"][0].update(retrieved_at="2026-12-23T12:30:00Z"), "BLOCKED"),
    (lambda p: p["evidence"][0].update(source_type="secondary"), "BLOCKED"),
    (lambda p: p["evidence"][0].update(verdict="UNVERIFIED"), "BLOCKED"),
    (lambda p: p["evidence"][0].update(verdict="CONTRADICTED"), "SKIP"),
    (lambda p: p["evidence"][0].update(checked_by=p["proposer"]), "BLOCKED"),
    (lambda p: p.update(risk_reviewer="fixture researcher"), "BLOCKED"),
    (lambda p: p.update(trigger="NOT_MET"), "WAIT"),
    (lambda p: p.update(trigger="UNKNOWN"), "BLOCKED"),
    (lambda p: p.update(quantity="23"), "SKIP"),
    (lambda p: p.update(quantity="22.1"), "BLOCKED"),
    (lambda p: p.update(roundtrip_slippage_per_share="-0.10"), "BLOCKED"),
    (lambda p: p.update(entry="NaN"), "BLOCKED"),
    (lambda p: p.update(product="futures"), "BLOCKED"),
    (lambda p: p["required_claims"].pop("costs"), "BLOCKED"),
    (lambda p: p["market_checks"].update(event_window="FAIL"), "SKIP"),
    (lambda p: p.update(evidence=[]), "BLOCKED"),
])
def test_fail_closed(change, decision):
    p = packet()
    change(p)
    r = evaluate(p, AS_OF)
    assert r["decision"] == decision
    assert r["execution_authorized"] is False


def test_duplicate_report_cannot_create_independence():
    p = packet()
    p["required_claims"]["instrument"]["min_independent_sources"] = 2
    same = copy.deepcopy(p["evidence"][0])
    same.update(primary_url=same["primary_url"] + "?tracking=123",
                publisher="ALIAS PUBLISHER", checked_by="another researcher")
    p["evidence"].append(same)
    assert evaluate(p, AS_OF)["decision"] == "BLOCKED"
    same.update(primary_url="https://second.invalid/instrument",
                publisher="second publisher")  # same excerpt via another host
    assert evaluate(p, AS_OF)["decision"] == "BLOCKED"
    same.update(excerpt="Separate observed fixture")
    assert evaluate(p, AS_OF)["decision"] == "READY_TO_REVIEW"


def test_skip_has_priority_over_wait_or_missing():
    p = packet()
    p["market_checks"]["liquidity"] = "FAIL"
    p["trigger"] = "NOT_MET"
    p["evidence"] = []
    r = evaluate(p, AS_OF)
    assert r["decision"] == "SKIP"
    assert {"SKIP", "WAIT", "BLOCKED"} <= {v["status"] for v in r["reasons"]}


def test_concurrent_journal_records_preserved_and_hash_verified(tmp_path):
    def review(i):
        p = packet()
        p["proposal_id"] = f"TEST-{i}"
        if i % 2:
            p["trigger"] = "NOT_MET"
        return record_review(p, tmp_path, AS_OF)
    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(review, range(20)))
    assert len(list(tmp_path.glob("*.json"))) == 20
    assert not list(tmp_path.glob(".review-*"))
    for record, path in results:
        persisted = json.loads(path.read_text())
        assert record == persisted
        digest = persisted.pop("record_sha256")
        assert digest == hashlib.sha256(_canonical(persisted)).hexdigest()
        assert persisted["packet_sha256"] == hashlib.sha256(_canonical(persisted["packet"])).hexdigest()
        assert persisted["decision"] in ("READY_TO_REVIEW", "WAIT")
        assert persisted["execution_authorized"] is False
        if os.name == "posix":
            assert path.stat().st_mode & 0o077 == 0


@pytest.mark.parametrize("raw", ['{"proposal_id":"x","proposal_id":"y"}', '{"value":1e999}', 'invalid'])
def test_cli_records_blocked_invalid_inputs(tmp_path, raw):
    path = tmp_path / "packet.json"
    path.write_text(raw)
    out = tmp_path / "out"
    result = subprocess.run([sys.executable, "-m", "runtime.tradegate", "review",
                             "--packet", str(path), "--out-dir", str(out), "--as-of", AS_OF],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 2, result.stderr
    receipt = json.loads(result.stdout)
    assert receipt["decision"] == "BLOCKED"
    assert len(list(out.glob("*.json"))) == 1


def test_cli_ready_and_wait_are_actual_user_entrypoint(tmp_path):
    path = tmp_path / "packet.json"
    out = tmp_path / "out"
    for trigger, expected, code in (("MET", "READY_TO_REVIEW", 0), ("NOT_MET", "WAIT", 2)):
        p = packet()
        p["trigger"] = trigger
        path.write_text(json.dumps(p))
        result = subprocess.run([sys.executable, "-m", "runtime.tradegate", "review",
                                 "--packet", str(path), "--out-dir", str(out), "--as-of", AS_OF],
                                capture_output=True, text=True, check=False)
        assert result.returncode == code, result.stderr
        receipt = json.loads(result.stdout)
        assert receipt["decision"] == expected
        assert receipt["execution_authorized"] is False
    assert len(list(out.glob("*.json"))) == 2
