# Evidence

This page is generated. Don't edit it.

| Command | Use |
|---|---|
| `uv run poe evidence` | Measures everything except MLJAR again and rewrites this page. Takes about a minute. |
| `uv run poe evidence --check` | Fails when a number moved by more than 2%. |
| `uv run --extra mljar poe evidence --with-mljar` | Also repeats the MLJAR comparison, which takes about half an hour. |

The exact numbers are in [evidence.json](evidence.json). Every power figure in the documentation must appear there or in `guardrails.yaml`, and a test checks this.

## The dataset

This is `data/Combined.xlsx`.

| Fact | Value |
| --- | --- |
| Rows | 7,822, one per hour |
| Period | 2024-01-16 00:00 to 2024-12-07 00:00, Malaysian time |
| Missing | 3 hours, 2024-06-30 16:00 to 2024-06-30 18:00 |
| Power | 3.6 to 765.4 kW, mean 210.5 kW |
| Current per phase | mean 369 A, highest 1,418 A |
| SHA-256 | `feb98187941bd8dd664dee5c25309c6215581be11478b0fa770d984d265ef858` |

## What the data checks find in it

| Result | Rows |
| --- | --- |
| Received | 7,822 |
| Accepted | 7,809 |
| Refused: `phase_sum_mismatch` | 7 |
| Refused: `power_exceeds_apparent` | 6 |
| Kept, but flagged: `energy_rate_mismatch` | 1 |
| Kept, but flagged: `spike` | 465 |
| Hours without an accepted reading | 16 |

The checks are described in [the guardrails](guardrails.md#data).

## Accuracy of the packaged model

The newest 12 weeks are cut into six windows of 14 days. For each window a new model learns only from readings before it. Then it forecasts every hour of the window one hour ahead, through the same code that serves live forecasts.

All errors on this page are mean absolute errors (MAE) in kW. "Same hour last week" simply repeats the value from seven days earlier.

| Window starts | Same hour last week | Model | Model, readings 1 h late | Model, readings 2 h late |
| --- | --- | --- | --- | --- |
| 2024-11-23 | 20.2 | 14.5 | 17.7 | 20.0 |
| 2024-11-09 | 15.4 | 12.1 | 18.7 | 19.7 |
| 2024-10-26 | 61.4 | 17.1 | 31.7 | 35.7 |
| 2024-10-12 | 41.7 | 21.6 | 33.2 | 37.3 |
| 2024-09-28 | 27.0 | 18.9 | 28.7 | 26.7 |
| 2024-09-14 | 52.9 | 27.4 | 39.3 | 44.5 |
| Mean | 36.4 | 18.6 | 28.2 | 30.6 |

## Why the latest readings are inputs

The notebooks used 30 inputs. The service adds the three latest readings.

| Window starts | Same hour last week | Notebook inputs | With the latest readings |
| --- | --- | --- | --- |
| 2024-11-23 | 20.2 | 25.2 | 14.1 |
| 2024-11-09 | 15.4 | 22.2 | 12.7 |
| 2024-10-26 | 61.4 | 39.8 | 18.2 |
| 2024-10-12 | 41.7 | 37.9 | 23.1 |
| 2024-09-28 | 27.0 | 46.7 | 22.3 |
| 2024-09-14 | 52.9 | 47.2 | 27.5 |
| Mean | 36.4 | 36.5 | 19.6 |

## What happens when readings arrive late

"Trained for on time" is a model that learned as if every reading arrived on time. As soon as the newest reading is missing, it is far worse than repeating last week. A model trained for the delay stays clearly better than last week for two hours. After that the gain is too small to rely on.

| Newest reading | Trained for on time | Trained for this delay | Same hour last week |
| --- | --- | --- | --- |
| on time | 19.8 | 18.6 | 36.4 |
| 1 h late | 94.5 | 28.2 | 36.4 |
| 2 h late | 105.8 | 30.6 | 36.4 |
| 3 h late | 107.3 | 33.6 | 36.4 |
| 4 h late | 108.2 | 35.1 | 36.4 |
| 5 h late | 108.9 | 36.8 | 36.4 |
| 6 h late | 109.2 | 36.6 | 36.4 |

## Why training hides some older readings

A model that never saw a missing input reacts badly to the first one. So a share of the older inputs is hidden at random during training. "One reading missing" removes the value from two hours before the forecast hour. Each number is the mean of eight random choices, because a single one can be off by half a kilowatt.

The service hides 10%. Between 5% and 20% the result hardly changes.

| Hidden in training | All readings present | One reading missing |
| --- | --- | --- |
| 0% | 19.6 | 23.7 |
| 5% | 19.1 | 20.0 |
| 10% | 18.8 | 19.4 |
| 20% | 19.0 | 19.2 |

## LightGBM and MLJAR

Both trainers get the same rows and inputs. MLJAR follows the packaged plan: five algorithms, time-ordered validation and an ensemble.

| Window starts | LightGBM | MLJAR |
| --- | --- | --- |
| 2024-11-23 | 14.5 | 17.8 |
| 2024-11-09 | 12.1 | 17.8 |
| 2024-10-26 | 17.1 | 22.6 |
| 2024-10-12 | 21.6 | 28.0 |
| 2024-09-28 | 18.9 | 24.5 |
| 2024-09-14 | 27.4 | 27.1 |
| Mean | 18.6 | 23.0 |

## The first model of a new installation

This is the model that `chiller train` makes from the bundled data, judged on the newest 336 hours.

| Measure | Value |
| --- | --- |
| Mean absolute error | 14.5 kW |
| Same hour last week | 20.2 kW |
| Root mean squared error | 26.7 kW |
| R² | 0.984 |
| Mean error (bias) | -1.4 kW |
| Working hours, 09:00 to 22:59 | 20.5 kW |
| Other hours | 6.1 kW |
| Weekdays | 15.8 kW |
| Weekends | 11.2 kW |
| Gates passed | G2, G3, G5, G6 |
