# Roadmap

What is missing, in the order that makes sense. Each item ends with the test that proves it, so a person or an agent can start with that test.

## Only the owner can do this

Change the eduroam, Wi-Fi and Firebase passwords that the first version of the device used. Its passwords were moved out of the repository, but the address of the database is still in old commits, so its rules have to protect it.

**Done when** the old passwords no longer work, the Firebase API key is restricted to the Identity Toolkit API, which is the only one the device needs it for, and [the database rules](runbook.md#connect-the-esp32) are published.

## Next

### Tell somebody when something fails (M7, M5)

Today you have to look at the dashboard. Grafana can send mail or a chat message.

**Done when** a stack test stops the feed, and a fake mail server receives one message about old data and one when it recovers.

### Learn from the newest two weeks (refit)

The live model never sees the newest 14 days, because they were needed to judge it. After it passes, train the same plan again on everything.

**Done when** a backtest shows a lower error than without the refit, and `chiller reproduce` rebuilds both models.

### Holidays and semester calendar (T8)

The load of a campus depends on them. This needs the official dates of the university for each year of data.

**Done when** `uv run poe evidence` shows a lower mean error, and the look-ahead test covers the new inputs.

### A live feed of the building meter

Only the ESP32 is live, and the model learns from the building meter. Ask the building management for an automatic export.

**Done when** `building_meter` gets new readings every hour, and the live error on the dashboard is no longer empty.

## Later

| Item | Done when |
|---|---|
| **Win in several windows (G7).** The gates look at three windows instead of one | A model that wins only in the newest window is refused |
| **Trial on live data (G8).** The waiting model already forecasts in the background. Its live error must decide | `chiller promote` refuses a model without some days of live forecasts, unless forced |
| **Go back by itself (M1).** If the live error stays high for two days, the previous model returns | A test feeds bad days and sees the older version live again |
| **Notice drift (M2, M3).** Compare the inputs and forecasts of a week with the training data | A shifted input raises an alert and starts a training |
| **Backups.** Nothing is saved automatically. Losing the volume loses the refused readings, the forecasts and the models | A stack test deletes the volumes, restores the backup and gets the same `chiller status` |
| **A neural network as challenger.** The LSTM had the lowest error in [the notebooks](research.md) | It beats LightGBM in all six windows of the evidence, with the same inputs and no look at the holdout |
| **Kubernetes.** The same images on k3s with CronJobs, if you want to learn it. One computer doesn't need it | The stack test passes against k3s |

## Not planned

- **An API for forecasts.** Everything reads the database or the dashboard. Build one when a program needs it.
- **Forecasts for tomorrow.** They need another model, because [the latest readings](evidence.md#why-the-latest-readings-are-inputs) are not known a day ahead.
