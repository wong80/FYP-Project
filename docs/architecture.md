# Architecture

```mermaid
flowchart LR
    meter[Power meters] --> esp[ESP32]
    esp --> card[(SD card)]
    esp --> firebase[(Firebase)]
    excel[Excel export of the building] --> ingest
    firebase --> ingest
    card --> ingest
    subgraph service [Forecasting service]
        ingest[Check and store<br>every hour] --> db[(PostgreSQL)]
        db --> train[Train and judge<br>every week]
        train --> registry[(MLflow)]
        registry --> score[Forecast<br>every hour]
        db --> score
        score --> db
        db --> grafana[Grafana]
    end
```

## One hour in the life of the service

1. At minute 5 `chiller ingest-firebase` fetches new readings, turns minutes into hourly means, and checks them. Good ones go to `readings`, refused ones to `quarantine`.
2. At minute 10 `chiller score` loads the live model from MLflow and forecasts the hour that comes next. If the readings are too old or the model can't be loaded, it repeats the same hour of last week and marks the forecast as `fallback`.
3. On Sunday at 02:30 `chiller train` trains a new model on everything except the newest 14 days, judges it on those 14 days, and stores it with its results. The [gates](guardrails.md#gates) decide whether it may go live.

All jobs are commands of one program, `chiller`. The schedule is in `service/crontab`. You can run any command by hand at any time, because repeating one never stores the same thing twice.

## Containers

| Container | Job |
|---|---|
| `db` | PostgreSQL with TimescaleDB: readings, forecasts and the record of every job |
| `mlflow` | Every trained model with its settings and results |
| `init` | Creates or upgrades the tables, imports the bundled data, then stops |
| `scheduler` | Runs the jobs at their times |
| `grafana` | The dashboard. Everyone in the network can look, nobody can change it without the password |

## Where to change what

| You want to change | Code | Tests |
|---|---|---|
| A check on incoming readings | `service/src/chiller_forecast/domain/validation.py` | `service/tests/unit/test_validation.py` |
| An input of the model | `service/src/chiller_forecast/domain/features.py` | `service/tests/unit/test_features.py` |
| When a new model may go live | `service/src/chiller_forecast/domain/gates.py` | `service/tests/unit/test_evaluation_and_gates.py` |
| What happens when readings are late | `service/src/chiller_forecast/domain/forecasting.py` | `service/tests/unit/test_forecasting.py` |
| How a model is trained | `service/src/chiller_forecast/adapters/trainers/` | `service/tests/unit/test_trainers.py` |
| The steps of a job | `service/src/chiller_forecast/jobs/` | `service/tests/integration/test_model_jobs.py` |
| Tables and queries | `service/src/chiller_forecast/adapters/` | `service/tests/integration/test_database.py` |
| The dashboard | `deploy/grafana/dashboards/chiller-forecast.json` | `service/tests/integration/test_dashboard.py` |
| Containers and settings | `docker-compose.yml` | `service/tests/unit/test_deployment.py` and `service/tests/stack/test_stack.py` |
| The device | `firmware/lib/telemetry/` | `firmware/tests/` |
| A rule of this repository | `tools/policy/` | `tools/tests/` |

The service has four layers, and imports only go downwards: commands, jobs, adapters, domain. [Decision 12](decisions/0012-the-domain-only-calculates.md) explains why.

## Agreements between the parts

- **Device and service** share the message format in [the contract](../contracts/README.md). Both sides are tested against the same samples.
- **Every command** prints one JSON object to the standard output and its log to the error output. Exit code 0 means done, 1 failed, 2 wrong usage, and 3 done but the answer is no, for example when a new model failed a gate or there was nothing to replay.
- **Every time** is Malaysian time (UTC+8). An hour is named by its start: the reading of 14:00 covers 14:00 to 14:59 for the ESP32. The export of the building has one snapshot per hour.
- **The database** never loses information: stored readings aren't overwritten, refused ones are kept with the reason, and each forecast keeps the model version that made it.
