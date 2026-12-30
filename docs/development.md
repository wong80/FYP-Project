# Development guide

The rules are in [AGENTS.md](../AGENTS.md). This page has the recipes.

## Set up

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git, then:

```bash
uv sync
uv run poe check
```

`uv sync` installs Python and all tools into `.venv`. Nothing else is needed: tests bring their own database server and C++ compiler. Docker is only needed for `poe up` and `poe stack`.

## The loop

1. Make a worktree for the task, so that several people or agents can work at once:

    ```bash
    git worktree add ../fyp-late-data -b late-data
    ```

2. Write a test that fails. Run only that one:

    ```bash
    uv run poe test -k name_of_the_test
    ```

3. Commit it as `test: …`. Then write the code until the test passes.
4. Ask whether the tests would notice a mistake. This command changes one operator, number or result at a time and lists the changes that no test noticed:

    ```bash
    uv run poe mutants service/src/chiller_forecast/domain/gates.py service/tests/unit/test_evaluation_and_gates.py
    ```

    It works on copies, so your files stay as they are. Some changes make no difference, such as `>` instead of `>=` for a measured number.
5. Run `uv run poe check` and commit.

## What runs where

| Task | Needs | Takes about | In CI |
|---|---|---|---|
| `uv run poe check` | nothing | 1 minute, 3 in a new worktree, 8 on a new Windows machine | Linux and Windows |
| `uv run poe evidence --check` | nothing | 1 to 2 minutes | Linux and Windows |
| `uv run --extra mljar poe test -m slow` | Java and the internet | 1 minute | Linux |
| `uv run poe stack` | Docker | 3 minutes | Linux |
| `uv run poe firmware-build` | the PlatformIO registry | 5 minutes at first | Linux and Windows, all five programs |

The first run on a machine also builds the C++ library for the firmware tests. Claude Code gives a command ten minutes in this repository, set in `.claude/settings.json`.

CI also runs the database tests on the TimescaleDB image. To do the same here:

```bash
docker run --detach --name chiller-test-db --env POSTGRES_PASSWORD=test --publish 127.0.0.1:55432:5432 timescale/timescaledb:2.17.2-pg16
```

Set `TEST_DATABASE_URL` to `postgresql://postgres:test@127.0.0.1:55432/postgres` and run `uv run poe test service/tests/integration`. Each test gets its own database on that server.

## Recipes

### Add a guardrail

1. Add a row to [the guardrails](guardrails.md) with the next free number and the status `enforced`.
2. Write the test and mark it with `@pytest.mark.proves("D11")`.
3. If it has a limit, add it to `service/src/chiller_forecast/guardrails.yaml` and to the class in `service/src/chiller_forecast/config.py`.
4. Write the code. A check on readings belongs in `service/src/chiller_forecast/domain/validation.py`, a gate in `service/src/chiller_forecast/domain/gates.py`.

### Add an input for the model

1. Add it to `service/src/chiller_forecast/domain/features.py`. The test for looking ahead covers it by itself.
2. Run `uv run poe evidence` and compare the numbers with the committed ones. Keep the input only if the mean error falls.
3. Commit the new numbers together with the code.

A stored model refuses inputs that it doesn't know, so a new model has to be trained after the upgrade.

### Add a source of readings

1. Add its name and its usual delay to `sources` in `service/src/chiller_forecast/guardrails.yaml`.
2. Write a reader in `service/src/chiller_forecast/adapters/` that returns a table with one row per hour. `service/src/chiller_forecast/adapters/workbook.py` is the shortest example.
3. Add a command to `service/src/chiller_forecast/cli.py`. Checking, storing and refusing readings already works for every source.

### Change the database

Add a file with the next number to `service/src/chiller_forecast/adapters/migrations`. Never change one that is already on the main branch.

### Change the dashboard

Edit it in Grafana, export the JSON and replace `deploy/grafana/dashboards/chiller-forecast.json`. The tests run each query against a database and check that no panel shows an error.

### Make a decision

Copy the template in [decisions](decisions/README.md) and mark a test with its number.

### Upgrade the dependencies

```bash
uv lock --upgrade
uv sync
uv run poe check
uv run poe evidence --check
uv run poe stack
```

These versions are pinned in other places:

| What | Where |
|---|---|
| uv, Python and supercronic with its checksums | `service/Dockerfile` |
| uv for CI | `.github/workflows` |
| TimescaleDB | `docker-compose.yml`, `.github/workflows/ci.yml` and the command [above](#what-runs-where) |
| Grafana | `docker-compose.yml` |
| PlatformIO | `pyproject.toml`, task `firmware-build` |
| Firebase emulator with its checksum | `firmware/tests/test_database_rules.py` |
| ESP32 platform and libraries | `firmware/platformio.ini` |
| GitHub actions, by commit | `.github/workflows` |
| What the source-only package `mljar-scikit-plot` needs | `pyproject.toml`, section `tool.uv.dependency-metadata` |

The actions are `actions/checkout` 7.0.1 and `astral-sh/setup-uv` 10.4.2. A new LightGBM version may move the evidence a little. If the change is an improvement or tiny, run `uv run poe evidence` and commit the numbers.
