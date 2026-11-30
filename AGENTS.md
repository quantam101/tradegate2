# Build and maintenance instructions

## Live data

When a screen needs timely updates, use the application's existing authorized event stream or subscription when available. Load an initial snapshot, reconcile missed changes after reconnect, ignore duplicate or stale deliveries, and release listeners on teardown or account change. Keep offline queues durable where supported. Where an upstream API only offers polling, bound the interval, prevent overlapping requests, back off after failures and stop when the result is final or the view is closed.

Verify the normal user path with two authorized sessions, an idle interval and a disconnect/reconnect. Check that updates arrive once, state converges and idle clients do not repeatedly fetch unchanged records without a documented need.

## Replacing code

Trace the active entry point, callers, deployment configuration and supported data formats before rewriting a feature. Modify the existing implementation where practical. When replacing it, migrate callers and remove superseded code after checking dynamic references, compatibility requirements and rollback dependencies. Exercise the affected workflow and run the project's build and regression checks. Report measured results and outstanding gaps.

Both sections are checked in CI by `node scripts/change-discipline-guard.mjs`: it fails on timer-driven fetching in client code and on versioned copies of source files (`_v2`, `.old`, `-copy`). A timer that is bounded per the rules above, or makes no request, carries a `timer-ok: <reason>` comment.
