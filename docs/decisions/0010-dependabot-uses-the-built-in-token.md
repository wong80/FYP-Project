# The Dependabot auto-fix is a tested tool that needs no secret

- Status: accepted
- Date: 2026-12-29

## Problem

The auto-fix was 400 lines of JavaScript inside a workflow file, which nobody could run or test locally. It read alerts with a personal token, and the last run failed with `401: Bad credentials` after that token stopped working. It also changed version numbers without looking at `uv.lock`, which now decides what gets installed.

## Decision

The logic is a Python package in `tools/dependabot` that uses the standard library only. The workflow is a thin wrapper that runs it with the token GitHub creates for each run, with `vulnerability-alerts: read`. GitHub added that permission in [September 2026](https://github.blog/changelog/2026-09-03-github-actions-early-september-2026-updates/).

## Proof

`uv run poe test tools/tests/dependabot` runs whole repairs against a local imitation of GitHub, real Git repositories and real `uv` lock files. The rehearsal workflow reads the real alerts with the real permissions after every change to the tool.

## Consequences

- There is no token to renew, store or leak.
- Other repositories that call the workflow must grant `vulnerability-alerts: read`.
- The built-in token may not change workflow files, so the tool reports those alerts instead of fixing them.
- Checks on a pull request opened this way wait until a maintainer approves the run.
