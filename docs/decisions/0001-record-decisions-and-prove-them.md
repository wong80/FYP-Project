# Record decisions and prove them with tests

- Status: accepted
- Date: 2026-12-29

## Problem

People and coding agents change this repository without knowing its history. A reason that exists only in a chat or a commit message gets lost, and then somebody undoes the decision by accident.

## Decision

- Each decision that is expensive to reverse gets a record in this folder.
- Each accepted decision and each enforced guardrail has a test marked with its number.
- Code has no comments. A comment can become wrong without anyone noticing, a test can't. Names, types and tests say what the code does. Reasons are in Markdown.
- `uv run poe policy` checks all of this, and also that links, commands and file names in the documentation exist.

## Proof

`tools/tests/test_traceability.py` shows that a decision without a test, and a test for an unknown decision, are both reported. `tools/tests/test_comments.py` does the same for comments in every language used here.

## Consequences

An agent can search for `proves("D4")` and see at once what must keep working. A new rule costs a little more, because it needs its test. Some tools want settings inside comments, such as `noqa`. Those are not allowed either, so the code has to satisfy the tool.
