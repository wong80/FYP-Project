# The dashboard separates live forecasts from replays

- Status: accepted
- Date: 2026-12-29

## Problem

There is no live feed of the building meter yet, so the dashboard mostly shows replays: past hours that were forecast afterwards. A replay is useful, but it is not proof that the service works live. Mixing both in one number would look better than the truth.

## Decision

- Each forecast has a kind: live or replay. Errors are calculated for each kind separately.
- A forecast counts as live only if it was stored before its hour began.
- Missed hours are never filled in later.
- A forecast that repeats last week is marked as fallback and has its own line in the chart.

## Proof

`service/tests/integration/test_dashboard.py` runs each query of the dashboard against a database that has both kinds and checks the numbers. `service/tests/stack/test_stack.py` checks every panel in a real Grafana.

## Consequences

The live number stays empty until live data arrives. That is correct.
