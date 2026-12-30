# Numbered SQL migrations, and TimescaleDB is optional

- Status: accepted
- Date: 2026-12-29

## Problem

The first version ran one schema file at each start. That creates a table but never changes one, so an existing installation could not be upgraded. Tests against the real schema needed Docker, because the file demanded TimescaleDB.

## Decision

- Schema changes are numbered SQL files in `service/src/chiller_forecast/adapters/migrations`. Each one runs once, in its own transaction, and its checksum is stored.
- Changing a file that already ran is refused. Add a new one instead.
- The schema uses TimescaleDB when the server offers it and works on plain PostgreSQL too.

## Proof

`service/tests/integration/test_database.py` covers a first start, two containers starting together, a failing migration and a changed file. CI runs the same tests on the TimescaleDB image that production uses.

## Consequences

Tests get a private database in milliseconds, so they can run in parallel. Production keeps TimescaleDB, which stays fast with years of readings. Undoing a change means writing another migration.
