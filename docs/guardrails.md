# Guardrails

Rules that protect the forecasts. Each enforced rule has at least one test marked `@pytest.mark.proves("D4")` with its number, and `uv run poe policy` fails when one is missing. Rules marked `planned` are on [the roadmap](roadmap.md).

The limits are in `service/src/chiller_forecast/guardrails.yaml`. [The runbook](runbook.md#change-a-limit) explains how to change one.

## Data

Only trustworthy readings reach a model. A refused reading isn't deleted: it goes to the `quarantine` table with the reason, where [a person can review it](runbook.md#review-refused-readings).

| ID | Rule | If it fails | Status |
|---|---|---|---|
| D1 | A batch has every required column, and every value is a number | The whole batch is refused | enforced |
| D2 | A time is on the full hour, unique, not in the future and not before `earliest_timestamp` | The reading is refused | enforced |
| D3 | Voltages, currents and total power are physically possible | The reading is refused | enforced |
| D4 | Total power equals the sum of the three phases | The reading is refused | enforced |
| D5 | Real power is not above voltage times current | The reading is refused | enforced |
| D6 | The energy counter never runs backwards, and its steps fit the power | Backwards: refused. Odd step: flagged | enforced |
| D7 | Power doesn't stay exactly the same for many hours | The whole run is refused | enforced |
| D8 | Power is not far from what is usual for this hour of the week | The reading is kept and flagged | enforced |
| D9 | Missing hours are recorded and never filled with made-up values | The hour stays empty | enforced |
| D10 | The training window has readings for almost every hour | Training is skipped | enforced |

D8 only flags because most unusual readings are real: compressors switch in steps, and semester breaks change the load. The [evidence page](evidence.md#what-the-data-checks-find-in-it) shows how many readings each rule catches.

## Training

The model learns under the same conditions in which it will forecast.

| ID | Rule | How | Status |
|---|---|---|---|
| T1 | Validation never looks into the future | Holdout and folds always come after the readings that a model learned from | enforced |
| T2 | Training, forecasting and replay use the same inputs | One function builds them | enforced |
| T3 | No input uses a reading that wasn't available yet | A test changes later readings and expects identical inputs | enforced |
| T4 | A new training needs at least a week of new readings | Otherwise it is skipped | enforced |
| T5 | The training window grows with the data up to `max_history_days` | Older readings drop out | enforced |
| T6 | The training budget is fixed | A fixed plan instead of a time limit, and limits on CPU and memory | enforced |
| T7 | A model can be rebuilt exactly | Data version, settings, seed, packages and commit are stored with it, and [its inputs are the same on every computer](decisions/0013-every-computer-calculates-the-same-inputs.md) | enforced |
| T8 | The model knows public holidays and the semester calendar | Extra inputs | planned |

## Gates

A new model is judged on the newest 14 days, which it has never seen. The live model is judged on the same hours. One failed gate is enough to refuse the new model.

| ID | Rule | Why | Status |
|---|---|---|---|
| G1 | Its error is clearly below that of the live model | Noise must not swap models | enforced |
| G2 | Its error is clearly below that of repeating the same hour of last week | Otherwise the model is useless | enforced |
| G3 | R² is above a fixed limit | Something is broken if not | enforced |
| G4 | It isn't clearly worse in working hours, other hours, weekdays or weekends | A better average can hide a bad peak | enforced |
| G5 | Its mean error is close to zero | It must not always guess too high or too low | enforced |
| G6 | No forecast is negative or far above the highest power ever measured | Such values are impossible | enforced |
| G7 | It also wins in earlier two-week windows | One window can be luck | planned |
| G8 | It also wins on live data for some days before anyone sees its forecasts | The final proof | planned |

The first model goes live by itself when it passes. Later models wait for [your approval](runbook.md#approve-a-model-or-go-back).

## Monitoring

| ID | Rule | What you see | Status |
|---|---|---|---|
| M1 | The error of live forecasts is measured over the last 24 hours | A line on the dashboard | enforced |
| M2 | Inputs that drift away from the training data are noticed | An alert and an extra training | planned |
| M3 | Forecasts that drift are noticed | An alert | planned |
| M4 | A forecast never relies on readings that are too old | It repeats the same hour of last week, says so, and the data age turns red | enforced |
| M5 | Many refused readings within a day are noticed | An alert, because a meter is probably broken | planned |
| M6 | Every failed import and training is recorded | A red row on the dashboard | enforced |
| M7 | Somebody is told when one of these rules fails | A message instead of a dashboard that nobody looks at | planned |
