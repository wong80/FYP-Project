# Decisions

One file per decision that would be expensive to reverse or easy to misunderstand. Number them in order and don't edit an accepted one: write a new record that replaces it.

An accepted decision needs at least one test marked `@pytest.mark.proves("ADR-0001")` with its own number. `uv run poe policy` fails without it.

## Template

```text
# Title that states the decision

- Status: accepted
- Date: YYYY-MM-DD

## Problem

What forced a choice, in two or three sentences.

## Decision

What we do.

## Proof

The measurement or test that supports it, and the command that repeats it.

## Consequences

What gets easier, what gets harder, and when to revisit it.
```

Status is `accepted`, `superseded by NNNN` or `rejected`.
