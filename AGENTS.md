# Build and maintenance instructions

## Live data

When a screen needs timely updates, use the application's existing authorized event stream or subscription when available. Load an initial snapshot, reconcile missed changes after reconnect, ignore duplicate or stale deliveries, and release listeners on teardown or account change. Keep offline queues durable where supported. Where an upstream API only offers polling, bound the interval, prevent overlapping requests, back off after failures and stop when the result is final or the view is closed.

Verify the normal user path with two authorized sessions, an idle interval and a disconnect/reconnect. Check that updates arrive once, state converges and idle clients do not repeatedly fetch unchanged records without a documented need.

## Replacing code

Trace the active entry point, callers, deployment configuration and supported data formats before rewriting a feature. Modify the existing implementation where practical. When replacing it, migrate callers and remove superseded code after checking dynamic references, compatibility requirements and rollback dependencies. Exercise the affected workflow and run the project's build and regression checks. Report measured results and outstanding gaps.

## Distribution for releases and new creations

For software, identify a released version, supported platforms, a working install or demo URL and a reproducible user outcome before preparing a listing.

Use the [distribution shortlist tool](https://github.com/quantam101/unified-publisher-operator/blob/main/tools/distribution/shortlist.py) with the [destination catalog](https://github.com/alvinunreal/awesome-submitlist/blob/main/data/destinations.json) to find channels serving that audience. Verify each candidate on the publisher’s own site for eligibility, costs, submission rules and permitted links. For downloadable Mac or Windows products, [GetApps](https://getapps.cafe/about) is a potential curated channel. Record developer acceptance, licensing and payout terms as unknown until confirmed in writing.

Prepare channel-specific copy with one supported benefit, its evidence, the canonical landing page and one action. Record the channel, campaign, status, referral visits, conversions, cost and attributable revenue in the existing marketing tracker when available. Distinguish a prepared draft, an actual submission, an accepted listing and a paid conversion. Keep submission and spend within the owner's existing authorization.
