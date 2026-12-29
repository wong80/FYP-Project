# Working in this repository

Chiller power metering (ESP32 firmware), hourly forecasting (Python service) and the research behind it.

## Commands

Run everything from the repository root. The same commands work in PowerShell, bash and CI.

| Command | Use it for |
|---|---|
| `uv sync` | Install the locked toolchain. Needed once per clone or worktree. |
| `uv run poe check` | Everything that must pass before a commit. |
| `uv run poe test -k name` | One test. Arguments go to pytest. |
| `uv run poe fix` | Formatting and safe lint fixes. |
| `uv run poe policy` | Repository rules only. |

## Rules

1. **Test first.** Write the failing test, watch it fail for the right reason, then write the code. Commit the red test before the fix.
2. **No comments in code.** That includes docstrings and `noqa` or `type: ignore` markers, in every language and in code blocks. Say it with names, types and tests. Reasons go in Markdown. `poe policy` enforces this.
3. **Prove decisions.** A guardrail or an accepted decision needs a test marked `@pytest.mark.proves("D4")` or `@pytest.mark.proves("ADR-0003")`. `poe policy` fails when one is missing.
4. **Reproduce numbers.** A figure in the documentation comes from a command in this repository, never from memory.
5. **One home for each fact.** Link to it instead of repeating it.
6. **Never weaken a check to make it pass.** No skipped tests, looser thresholds or ignored warnings without a decision record.
7. **No secrets.** This repository is public. Values belong in files that git ignores.

## Parallel work

Give each task its own worktree and branch, then run `uv sync` in it. Tests use temporary directories and private databases, so worktrees can run at the same time.
