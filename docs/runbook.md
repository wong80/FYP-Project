# Runbook

How to run the forecasting service. All commands work in PowerShell and bash, from the repository root.

You need [Docker](https://docs.docker.com/get-started/get-docker/) and [uv](https://docs.astral.sh/uv/getting-started/installation/). The service uses about 1 GB of memory, and up to 2 GB more while it trains.

## Start it for the first time

1. Create your settings and choose three passwords:

    ```bash
    cp .env.example .env
    ```

    | Setting | Meaning |
    |---|---|
    | `POSTGRES_PASSWORD` | The account that owns the database |
    | `GRAFANA_DB_PASSWORD` | A read-only account, so the dashboard can't change data |
    | `GRAFANA_ADMIN_PASSWORD` | The `admin` user of Grafana. Looking at the dashboard needs no password |
    | `FIREBASE_…` | Only for [the live feed](#connect-the-esp32) |
    | `GRAFANA_PORT`, `MLFLOW_PORT` | Change them when another program uses the port |

    Choose all three passwords before the first start. They are stored then, and a change in `.env` doesn't reach them later.

2. Build and start everything. The bundled data of 2024 is imported by itself.

    ```bash
    uv run poe up
    ```

3. Train the first model. It goes live by itself if it passes the gates.

    ```bash
    docker compose exec scheduler chiller train
    ```

4. There is no live feed of the building yet, so forecast the last two weeks of the bundled data again:

    ```bash
    docker compose exec scheduler chiller replay --start 2024-11-23 --end 2024-12-08
    ```

5. Open <http://localhost:3000> and follow the link **Show the bundled 2024 data**.

## Look after it

| Question | Command |
|---|---|
| Is it healthy? | `docker compose exec scheduler chiller status` |
| What did the jobs do? | `docker compose logs --follow scheduler` |
| Forecast now instead of at minute 10 | `docker compose exec scheduler chiller score` |
| Train now even without a week of new data | `docker compose exec scheduler chiller train --force` |
| Can the live model be rebuilt exactly? | `docker compose exec scheduler chiller reproduce` |
| Stop it and keep all data | `docker compose down` |

All models with their settings and results are at <http://localhost:5000>. That address only works on the computer that runs the service.

## Approve a model, or go back

A new model waits as `challenger` until you approve it. The dashboard shows its results and every gate under **Model events**.

```bash
docker compose exec scheduler chiller promote 3 --reason "all gates passed, better at noon"
```

Going back is the same command with an older version. The next forecast uses it.

```bash
docker compose exec scheduler chiller promote 2 --reason "version 3 is worse in the evening"
```

When you trust the gates, set `training.auto_promote` to `true`.

## Import readings

An Excel export of the building, with the same columns as `data/Combined.xlsx`:

```bash
docker compose cp export.xlsx scheduler:/tmp/export.xlsx
docker compose exec scheduler chiller ingest-excel /tmp/export.xlsx
```

Times must be Excel dates or text like `2024-11-23 05:00`. Any other text is refused, because `01/02/2024` could mean two days.

The log from the SD card of an ESP32:

```bash
docker compose cp readings.csv scheduler:/tmp/readings.csv
docker compose exec scheduler chiller ingest-sd-log /tmp/readings.csv
```

Importing twice is harmless. Hours that are already stored stay as they are.

## Review refused readings

The dashboard tile **To review** counts them. Show the newest ones:

```bash
docker compose exec db psql --username=chiller --command="SELECT id, source, ts, reason FROM quarantine WHERE NOT reviewed ORDER BY ts DESC LIMIT 20"
```

What to do next depends on what you find:

- **The reading is wrong.** Mark it as reviewed. It stays refused and no longer counts:

    ```bash
    docker compose exec db psql --username=chiller --command="UPDATE quarantine SET reviewed = true WHERE id = 7"
    ```

- **You have a corrected export.** Import it. The new values are checked and stored right away. Then mark the old reading as reviewed.
- **The limit is too strict.** [Change it](#change-a-limit), remove the reading from the table and import the same file again. Then the reading is checked again:

    ```bash
    docker compose exec db psql --username=chiller --command="DELETE FROM quarantine WHERE id = 7"
    ```

## Change a limit

All limits are in `service/src/chiller_forecast/guardrails.yaml`. Edit the file, run `uv run poe check` to see which tests depend on the value, and start again with `uv run poe up`.

To try a value without rebuilding, put only the changed values in a second file:

```yaml
training:
  auto_promote: true
```

```bash
docker compose cp trial.yaml scheduler:/tmp/trial.yaml
docker compose exec scheduler chiller --guardrails /tmp/trial.yaml train --force
```

## Connect the ESP32

1. Open the Firebase console, then **Project settings > Service accounts**, and generate a private key. Save it in the folder `deploy` as `firebase-service-account.json`. Git ignores this file.
2. Open **Realtime Database > Rules**, replace everything with the content of `contracts/firebase-rules.json` and publish it. From then on a device can store its own readings and nothing else. If another program uses this database, add its rules first.
3. Set these values in `.env`:

    ```ini
    FIREBASE_DB_URL=https://your-project-default-rtdb.asia-southeast1.firebasedatabase.app
    FIREBASE_UID=the-user-id-of-the-device
    FIREBASE_SA_FILE=./deploy/firebase-service-account.json
    ```

4. Start again with `uv run poe up`. New readings are stored as source `esp32` every hour.

The model still learns from the building data. Set `training.source` to `esp32` when the device has collected at least 14 weeks: twelve to learn from and two to be judged on.

## Upgrade

```bash
git pull
uv run poe up
```

The tables are upgraded at the start, and no data is lost.

A model from the first release, before December 2026, can't be used any more, because it was stored in another format and expects other inputs. Train a new one with `chiller train --force`. Until then the service repeats last week and says so.

## When something is wrong

| You see | Reason | What to do |
|---|---|---|
| Data age is red | No new readings: device offline, network down, or no live feed | Check the device, then `docker compose logs scheduler` |
| "Same hour last week" instead of a forecast | Readings are late, there is no live model, or MLflow is down | `chiller status` names the reason |
| `init` failed with "password authentication failed" | The password in `.env` changed after the first start | Put the old one back |
| Training was skipped | Less than a week of new readings, or too many missing hours | The answer of the command names the reason |
| A model was refused | At least one gate failed | Read **Model events**. Approve it anyway only if you know why |
| A port is in use | Another program uses 3000 or 5000 | Change `GRAFANA_PORT` or `MLFLOW_PORT` in `.env` |

Delete everything, including all readings and models, and begin again:

```bash
docker compose down --volumes
```
