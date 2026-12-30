# Working in this repository

Chiller power metering (ESP32 firmware), hourly forecasting (Python service) and the research behind it. [The architecture](docs/architecture.md#where-to-change-what) says which file to change for what.

## Commands

Run everything from the repository root. The same commands work in PowerShell, bash and CI.

| Command | Use it for |
|---|---|
| `uv sync` | Install the locked toolchain. Needed once per clone or worktree |
| `uv run poe check` | Everything that must pass before you finish. Needs no Docker and no network |
| `uv run poe test -k name` | One test. Arguments go to pytest |
| `uv run poe fix` | Formatting and safe lint fixes. Split text beyond 100 characters yourself |
| `uv run poe policy` | Repository rules only, in seconds |
| `uv run poe mutants module tests` | Whether the tests notice mistakes in a module |
| `uv run poe evidence` | Measure the numbers in the documentation again |
| `uv run poe stack` | Test the real containers. Needs Docker |

`uv run poe` lists all tasks. [The development guide](docs/development.md) has recipes for adding a guardrail, a model input, a data source or a migration, and for upgrades.

## Rules

1. **Test first.** Write the failing test, watch it fail for the right reason, then write the code. Commit the red test before the fix. It is the only commit that may fail the check.
2. **No comments in code.** That includes docstrings and `noqa` or `type: ignore` markers, in every language and in code blocks. Say it with names, types and tests. Reasons go in Markdown.
3. **Prove decisions.** An enforced guardrail or accepted decision needs a test marked `@pytest.mark.proves("D4")` or `@pytest.mark.proves("ADR-0003")`. Before you change behaviour, search for the marks of the rule you touch.
4. **Measure numbers.** A figure in the documentation comes from a command in this repository. `docs/evidence.md` and `docs/evidence.json` are generated, so never edit them.
5. **One home for each fact.** Link to it instead of repeating it. Limits are only in `service/src/chiller_forecast/guardrails.yaml`.
6. **Never weaken a check to make it pass.** No skipped tests, looser limits or ignored warnings without a [decision record](docs/decisions/README.md).
7. **No secrets.** This repository is public. Values belong in `.env` and `firmware/include/secrets.h`, which git ignores.

`uv run poe policy` enforces rules 2, 3 and 7, and it also checks that links, commands and paths in the documentation exist.

## Good to know

- Each task gets its own worktree and branch, then `uv sync`. Tests use private databases and temporary folders, so worktrees can run at the same time.
- All times are Malaysian time (UTC+8), stored without a zone in tables of pandas.
- A command of the service prints one JSON object. Logs go to the error output. Exit code 3 means that it worked and the answer is no.
- Imports only go down: `cli`, `jobs`, `adapters`, `domain`. Calculations belong in `domain`, which never touches files, network or database.
- An applied migration and an accepted decision are never edited. Add a new one.
- The notebooks in `research/notebooks` and the file in `data` are a record. Don't change them.
