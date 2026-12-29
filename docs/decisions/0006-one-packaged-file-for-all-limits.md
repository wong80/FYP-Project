# One packaged file for all limits

- Status: accepted
- Date: 2026-12-29

## Problem

Limits that are spread over code, settings and documentation drift apart. A misspelled setting that is silently ignored is worse than an error.

## Decision

- All limits are in `service/src/chiller_forecast/guardrails.yaml`, inside the installed package.
- A second file can replace single values: `GUARDRAILS_PATH` or `chiller --guardrails`.
- Unknown names and impossible values are refused at the start.
- Each model stores the settings it was trained with.

## Proof

`service/tests/unit/test_config.py` checks that unknown names, wrong types and contradicting values are refused, and `service/tests/integration/test_cli_commands.py` that a second file changes the result of a command.

## Consequences

A changed limit is visible in the history of one file. The documentation names the settings and doesn't repeat their values.
