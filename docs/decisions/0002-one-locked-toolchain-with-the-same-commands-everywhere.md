# One locked toolchain with the same commands everywhere

- Status: accepted
- Date: 2026-12-29

## Problem

The service had its own environment and a list of pinned versions that pip only used when somebody remembered the right option. Linters, a compiler for the firmware tests and a database had to be installed by hand. Development happens on Windows, the service runs on Linux, and agents work on both.

## Decision

- [uv](https://docs.astral.sh/uv/) installs Python and every tool from one lock file.
- `poe` runs the tasks. A task is a plain command without shell syntax, so it works in PowerShell, bash and CI.
- The toolchain includes a small PostgreSQL server and a C++ compiler as Python packages. Tests need no Docker and no administrator rights.
- mypy checks the code strictly, but not the tests of the service. The published types of pandas can't describe a table indexed by time and reported about a hundred false errors there.

## Proof

`tools/tests/test_toolchain.py` checks that the same uv version builds the image and runs CI. CI runs `uv run poe check` on Linux and Windows.

## Consequences

Setting up a new clone or worktree is one command. The first `uv sync` downloads a few hundred megabytes. Upgrading is described in [the development guide](../development.md#upgrade-the-dependencies).
