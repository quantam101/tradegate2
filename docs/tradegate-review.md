# TradeGate2: offline six-stage proposal review

This is a deterministic, review-only implementation of the separation-of-
responsibility pattern. Existing paper strategies remain separate; this tool
does not place orders, call a broker, access a wallet, use paid APIs, or
change strategy parameters. It is not a recommendation or evidence of
profitability. Each stage is a function over the input and explicitly provided
source evidence, not a claim six independent AI agents ran.

## Try it with the explicitly fictional fixture

From the repository root:

```bash
python -m runtime.tradegate review \
  --packet examples/trade_review_synthetic.json \
  --as-of 2026-12-23T12:00:00Z \
  --out-dir data/tradegate/reviews
```

The example is deliberately synthetic. The fixed timestamp is for historical
replay; omit it for the current time. It is not an order ticket. Exit 0 means
READY_TO_REVIEW only; exit 2 means SKIP, BLOCKED or WAIT. Invalid input receives a
blocked receipt; a journal I/O failure returns no successful receipt.

The six stages are intake, market, research, chart, risk and planner.
Hard-rule failure takes priority, then incomplete evidence, then an unmet
trigger. Every unresolved reason remains recorded. For a real *review* packet,
supply the exact instrument/venue, time frame, rules, five minimum material
claim categories, primary-source excerpts/observed and retrieved dates,
reviewer attestations and explicit cost/risk assumptions. Additional material
claims must be listed in required_claims. The verifier and risk reviewer must be
different from the proposer; risk reviewer must also differ from evidence
reviewers. Distinct publishers, URL hosts and excerpts are required for
multiple sources; mirrors, repeated reports and duplicate excerpts do not add
an independent vote. This is conservative duplicate detection, not proof of
unrelated ownership, fact checking or identity authentication. An authorized
human must independently check the actual primary materials and attestations;
the review cannot turn user-supplied excerpts into verified facts. Do not
include credentials, private account statements or personal identifying data.

The first-line controls are independent from risk quorum inside the existing
paper mesh. The quorum fix now only counts recognized, distinct actual
strategy-branch, regime and sentiment votes and fails on malformed packets.
Neither vote uniqueness nor multiple analyses proves those sources independent.
Default thresholds, strategy settings, broker connections and scheduled
paper execution are unchanged. The review tool is opt-in and does not grant
approval or automatically trigger existing paper workflows.

The journal writes each review once to a new file with user-only defaults,
record hash and input hash, fsync and read-back. Default review directory is
excluded from version control; use a private local path, not a public share.
Application never overwrites prior receipts. This is not administrator-proof
storage or authenticated human approval. No fill or realized P&L is inferred.

## Cost-sensitivity gate

```bash
python -m runtime.tradegate cost-check --costs 5,10,20
python -m runtime.tradegate cost-check --costs 5,10,20 --start YYYY-MM-DD --end YYYY-MM-DD
```

The existing CLI fetches market data but submits no orders. Both model universes,
all cost scenarios, chronological aligned daily bars and positive sensitivity
at the highest requested cost are required; incomplete data/empty/missing
strategy or simulation becomes INCOMPLETE and exits nonzero. The live-data CLI
also checks date freshness, not exchange close status. Overlapping symbols are
fetched once. The second invocation evaluates fixed dates with sufficient
earlier indicator history, no parameter optimization. A fixed window is not
automatically out-of-sample; choose and lock it before evaluating or comparing.
The default full historical window is explicitly not certified unseen. No cost
estimate guarantees an actual fill or loss limit. Model capital and paper roles
remain unchanged. Compare like-for-like chronological holdouts, report fees,
drawdowns, all attempts and actual paper fills separately. No real-money order
may be submitted by this tool.
