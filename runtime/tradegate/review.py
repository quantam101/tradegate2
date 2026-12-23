"""Deterministic, offline proposal review. Never connects to a broker.

Six review stages are functions, not claims that six independent AI agents
ran. Source excerpts and attestations are operator-supplied; this module
checks completeness, freshness, lineage and arithmetic, not their truth.
READY_TO_REVIEW means inspect this record, never authorization to trade.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

MAX_PACKET_BYTES = 1_000_000
OUT_DIR = Path("data/tradegate/reviews")


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _time(value):
    if not _text(value):
        raise ValueError("timestamp missing")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timestamp must include timezone")
    return dt.astimezone(timezone.utc)


def _origin(value):
    if not _text(value):
        raise ValueError("primary source URL missing")
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("primary source must be HTTPS without credentials")
    if parsed.port not in (None, 443):
        raise ValueError("nonstandard source port")
    host = parsed.hostname.lower().removeprefix("www.")
    # Tracking parameters and fragment links do not establish a new source.
    return host, host + (parsed.path.rstrip("/") or "/")


def _decimal(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError("invalid decimal")
    try:
        d = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("invalid decimal") from exc
    if not d.is_finite() or abs(d) > Decimal("1e12"):
        raise ValueError("nonfinite or out-of-range decimal")
    return d


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def evaluate(packet, as_of=None):
    """Evaluate supplied proof at a fixed time. No fetch, trade or side effect."""
    historical = as_of is not None
    clock = datetime.now(timezone.utc)
    now = _time(as_of) if historical else clock
    if now > clock:
        raise ValueError("historical review time cannot be in the future")
    reasons = []
    stages = {}

    def add(stage, status, reason):
        reasons.append({"stage": stage, "status": status, "reason": reason})

    def stage(name, start):
        stages[name] = [r for r in reasons[start:]]

    if not isinstance(packet, dict):
        packet = {}
        add("intake", "BLOCKED", "proposal must be a JSON object")
    start = len(reasons)
    for name in ("proposal_id", "proposer", "instrument", "venue", "currency",
                 "timeframe", "holding_window", "entry_rule", "invalidation_rule",
                 "exit_rule", "policy_version"):
        if not _text(packet.get(name)):
            add("intake", "BLOCKED", f"missing {name}")
    if packet.get("product") != "cash_equity_long":
        add("intake", "BLOCKED", "only long whole-share cash equity review supported")
    stage("intake", start)

    start = len(reasons)
    market = packet.get("market_checks")
    if not isinstance(market, dict):
        market = {}
    for check in ("session", "event_window", "liquidity", "spread"):
        verdict = market.get(check)
        if verdict == "FAIL":
            add("market", "SKIP", f"{check}: hard rule failed")
        elif verdict != "PASS":
            add("market", "BLOCKED", f"{check}: required check missing or unknown")
    stage("market", start)

    start = len(reasons)
    claims = packet.get("required_claims")
    evidence = packet.get("evidence")
    if not isinstance(claims, dict) or not claims:
        add("research", "BLOCKED", "required claim rules missing")
        claims = {}
    for category in ('instrument', 'market', 'trigger', 'risk', 'costs'):
        if category not in claims:
            add('research', 'BLOCKED', f'missing required claim category: {category}')
    if not isinstance(evidence, list):
        add("research", "BLOCKED", "evidence list missing")
        evidence = []
    reviewers = set()
    for claim, rule in claims.items():
        if not _text(claim) or not isinstance(rule, dict):
            add("research", "BLOCKED", "invalid claim rule")
            continue
        max_age = rule.get("max_age_seconds")
        min_sources = rule.get("min_independent_sources")
        if (type(max_age) is not int or not 1 <= max_age <= 31_536_000
                or type(min_sources) is not int or not 1 <= min_sources <= 10):
            add("research", "BLOCKED", f"{claim}: invalid freshness or source requirement")
            continue
        supported = []
        publishers, hosts, urls, hashes = set(), set(), set(), set()
        for index, row in enumerate(evidence):
            if not isinstance(row, dict):
                add("research", "BLOCKED", f"malformed evidence #{index + 1}")
                continue
            if row.get("claim") != claim:
                continue
            try:
                host, url = _origin(row.get("primary_url"))
                observed, retrieved = _time(row.get("observed_at")), _time(row.get("retrieved_at"))
                publisher, excerpt = row.get("publisher"), row.get("excerpt")
                checked_by = row.get("checked_by")
                if (not _text(publisher) or not _text(excerpt) or not _text(checked_by)
                        or checked_by.strip().casefold() == str(packet.get("proposer", "")).strip().casefold()):
                    raise ValueError("missing primary excerpt, publisher or separate verifier attestation")
                if observed > retrieved or retrieved > now:
                    raise ValueError("future or inconsistent source timestamps")
                if (now - observed).total_seconds() > max_age:
                    raise ValueError("stale observation")
                if row.get("source_type") != "primary":
                    raise ValueError("not identified as primary evidence")
                if row.get("verdict") not in ("SUPPORTED", "CONTRADICTED"):
                    raise ValueError("unverified verdict")
                if row["verdict"] == "CONTRADICTED":
                    add("research", "SKIP", f"{claim}: contradicting primary evidence")
                    continue
                digest = hashlib.sha256(" ".join(excerpt.split()).casefold().encode()).hexdigest()
                pub = publisher.strip().casefold()
                if pub in publishers or host in hosts or url in urls or digest in hashes:
                    # Repeated publishers/hosts/URLs/excerpts cannot increase evidence count.
                    continue
                publishers.add(pub); hosts.add(host); urls.add(url); hashes.add(digest)
                supported.append(url)
                reviewers.add(checked_by.strip().casefold())
            except (ValueError, TypeError) as exc:
                add("research", "BLOCKED", f"{claim}: {exc}")
        if len(supported) < min_sources:
            add("research", "BLOCKED",
                f"{claim}: {len(supported)} distinct primary sources; {min_sources} required")
    stage("research", start)

    start = len(reasons)
    trigger = packet.get("trigger")
    if trigger == "NOT_MET":
        add("chart", "WAIT", "entry trigger not met")
    elif trigger != "MET":
        add("chart", "BLOCKED", "entry trigger unknown")
    stage("chart", start)

    start = len(reasons)
    risk = packet.get("risk_checks")
    if not isinstance(risk, dict):
        risk = {}
    for check in ("thesis", "account_limits", "cost_assumptions"):
        verdict = risk.get(check)
        if verdict == "FAIL":
            add("risk", "SKIP", f"{check}: hard rule failed")
        elif verdict != "PASS":
            add("risk", "BLOCKED", f"{check}: required check missing or unknown")
    reviewer = packet.get("risk_reviewer")
    if (not _text(reviewer) or reviewer.strip().casefold() == str(packet.get("proposer", "")).strip().casefold()
            or reviewer.strip().casefold() in reviewers):
        add("risk", "BLOCKED", "separate risk reviewer attestation missing")
    stage("risk", start)

    start = len(reasons)
    sizing = None
    if packet.get("product") == "cash_equity_long":
        try:
            entry, stop, qty, fee, slip, budget, cap = (
                _decimal(packet.get(k)) for k in ("entry", "stop", "quantity",
                    "roundtrip_fee_per_share", "roundtrip_slippage_per_share",
                    "planned_loss_limit", "position_value_cap"))
            if not (entry > stop > 0 and qty > 0 and qty == qty.to_integral_value()
                    and fee >= 0 and slip >= 0 and budget > 0 and cap > 0):
                raise ValueError("invalid entry/stop, whole share quantity, costs or limits")
            cost = (fee + slip) * qty
            notional = entry * qty
            loss = (entry - stop) * qty + cost
            sizing = {"quantity": str(qty), "notional": str(notional),
                      "modeled_roundtrip_cost": str(cost), "modeled_loss": str(loss),
                      "loss_limit": str(budget), "value_cap": str(cap)}
            if loss > budget or notional > cap:
                add("planner", "SKIP", "proposal exceeds stated risk or value limit")
        except (ValueError, InvalidOperation) as exc:
            add("planner", "BLOCKED", str(exc))
    stage("planner", start)
    priority = ("SKIP", "BLOCKED", "WAIT")
    decision = next((s for s in priority if any(r["status"] == s for r in reasons)),
                    "READY_TO_REVIEW")
    return {"schema_version": 1, "decision": decision, "as_of": now.isoformat(),
            "mode": "historical_review" if historical else "offline_review",
            "evidence_status": "SUPPLIED_ATTESTATIONS_NOT_INDEPENDENTLY_AUTHENTICATED",
            "execution_authorized": False, "actual_pnl": None,
            "stages": stages, "reasons": reasons, "sizing": sizing}


def _persist(record, directory):
    """Immutable-by-application record; publish only after full fsync.
    Does not claim protection from an administrator who can edit files.
    """
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    record = {**record, "review_id": uuid.uuid4().hex}
    payload = _canonical(record)
    digest = hashlib.sha256(payload).hexdigest()
    record["record_sha256"] = digest
    path = directory / (record["review_id"] + ".json")
    data = _canonical(record) + b"\n"
    fd, temporary = tempfile.mkstemp(prefix=".review-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        # Link creates an exclusive final filename (never replaces old reviews).
        os.link(temporary, path)
        if path.read_bytes() != data:
            raise OSError("review journal readback mismatch")
        if os.name == "posix":
            dirfd = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(dirfd)
            finally:
                os.close(dirfd)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return record, path


def record_review(packet, directory=OUT_DIR, as_of=None):
    result = evaluate(packet, as_of)
    return _persist({**result, "packet": packet,
                     "packet_sha256": hashlib.sha256(_canonical(packet)).hexdigest()},
                    directory)


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError("nonfinite JSON value")


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", required=True, type=Path)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    parser.add_argument("--as-of", help="Explicit timestamp for historical replay only")
    args = parser.parse_args(argv)
    raw = b""
    try:
        with args.packet.open("rb") as f:
            raw = f.read(MAX_PACKET_BYTES + 1)
        if len(raw) > MAX_PACKET_BYTES:
            raise ValueError("proposal exceeds size limit")
        packet = json.loads(raw, object_pairs_hook=_unique_pairs, parse_constant=_invalid_constant)
        _canonical(packet)  # Reject overflow-to-infinity and invalid JSON encodings.
        result = evaluate(packet, args.as_of)
    except (ValueError, UnicodeError, OSError, RecursionError) as exc:
        # Admission errors receive a blocked receipt. Persistence failures
        # propagate without a success receipt. No broker APIs are available.
        result = {"schema_version": 1, "decision": "BLOCKED",
            "mode": "invalid_input", "execution_authorized": False,
            "input_prefix_sha256": hashlib.sha256(raw).hexdigest(),
            "reasons": [{"stage": "intake", "status": "BLOCKED", "reason": str(exc)}]}
    else:
        result.update(packet=packet, packet_sha256=hashlib.sha256(_canonical(packet)).hexdigest())
    record, path = _persist(result, args.out_dir)
    print(json.dumps({"decision": record["decision"], "journal": str(path),
                      "review_id": record["review_id"], "execution_authorized": False}))
    if record["decision"] != "READY_TO_REVIEW":
        raise SystemExit(2)
