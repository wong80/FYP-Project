# The domain only calculates

- Status: accepted
- Date: 2026-12-29

## Problem

The rules that matter most are the checks, the inputs of the model, the forecast and the gates. When they are mixed with database and network code, a test needs a server and becomes slow, and an agent has to read everything to change one rule.

## Decision

The service has four layers. Each one may import only from the layers below it:

1. `cli.py` reads the arguments and prints the answer.
2. `jobs` runs one task from start to end.
3. `adapters` talks to the outside: database, files, Firebase, MLflow and the training libraries.
4. `domain` only calculates. It imports nothing that reads files, the network, settings of the computer or a database.

`config.py` holds the limits and is available to all. The tools in `tools` don't import each other.

## Proof

`uv run poe lint` checks these rules with import-linter. `tools/tests/test_import_boundaries.py` adds forbidden imports to a copy of the code and expects each one to be noticed.

## Consequences

The tests of the domain need no server and run in seconds. A job passes data to the domain and stores the result, which sometimes takes an extra line.
