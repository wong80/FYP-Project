# Chiller power forecasting

This project measures the electrical power of a campus chiller and forecasts it one hour ahead. It began as a final-year project (FYP) and is now set up so that people and coding agents can keep building on it safely.

![Dashboard with measured power, forecasts, errors and the live model](docs/images/dashboard.png)

| Part | What it does |
|---|---|
| [Firmware](docs/firmware.md) | An ESP32 reads the power meters every minute, logs to an SD card and uploads to Firebase |
| [Forecasting service](docs/architecture.md) | Checks the readings, forecasts the next hour and trains a new model every week. A new model has to pass [fixed rules](docs/guardrails.md) before it goes live |
| [Research](docs/research.md) | The notebooks that compared forecasting methods on the data of 2024 |

## How good are the forecasts?

This is the mean absolute error over six periods of two weeks that the model had never seen:

| Method | Error |
|---|---|
| Repeat the same hour of last week | 36.4 kW |
| This service | 18.6 kW |
| This service when readings arrive one hour late | 28.2 kW |
| This service when readings arrive two hours late | 30.6 kW |

`uv run poe evidence` measures these numbers again. [The evidence page](docs/evidence.md) has the details and the measurements behind the design.

## Try it

You need [Docker](https://docs.docker.com/get-started/get-docker/) and [uv](https://docs.astral.sh/uv/getting-started/installation/). The commands work in PowerShell and bash.

1. Copy the settings and choose the three passwords in `.env`:

    ```bash
    cp .env.example .env
    ```

2. Start everything, train a model on the bundled data, and forecast two past weeks:

    ```bash
    uv run poe up
    docker compose exec scheduler chiller train
    docker compose exec scheduler chiller replay --start 2024-11-23 --end 2024-12-08
    ```

3. Open <http://localhost:3000> and follow the link **Show the bundled 2024 data**.

[The runbook](docs/runbook.md) explains daily use, approving models, importing data and solving problems.

## Work on it

```bash
uv sync
uv run poe check
```

The first command installs the exact tools. The second runs every check and test that needs no Docker, the same way on Windows, on Linux and in CI. Rules are in [AGENTS.md](AGENTS.md), recipes in [the development guide](docs/development.md).

## Find your way

| Folder | Content |
|---|---|
| `service/` | The forecasting service and its tests |
| `firmware/` | The ESP32 programs, and a simulator that tests them on a computer |
| `contracts/` | The message format between the two |
| `deploy/` | Dashboard and database setup |
| `data/` | The readings of 2024 |
| `research/` | The notebooks |
| `tools/` | The checks, measurements and automation of this repository |

| Read | When you want to know |
|---|---|
| [Architecture](docs/architecture.md) | How it works, and where to change what |
| [Guardrails](docs/guardrails.md) | Which rules protect the forecasts |
| [Evidence](docs/evidence.md) | Which numbers support the design |
| [Decisions](docs/decisions/README.md) | Why it is built this way |
| [Data](docs/data.md) | What the columns, sources and tables mean |
| [Runbook](docs/runbook.md) | How to run it |
| [Firmware](docs/firmware.md) | How to wire, flash and check the device |
| [Roadmap](docs/roadmap.md) | What is missing, and how to tell when it is done |
| [Dependabot auto-fix](docs/dependabot.md) | How vulnerable packages get fixed |
