# Data

## The bundled dataset

`data/Combined.xlsx` has the hourly readings of the building's chiller for 2024. The [evidence page](evidence.md#the-dataset) lists its size, gaps and extremes. Times are Malaysian time, without a time zone in the file.

| Column | Unit | Meaning |
|---|---|---|
| `dateTime` | | Hour of the reading |
| `activePowerT` | kW | Total power. This is what the service forecasts |
| `activePowerA`, `activePowerB`, `activePowerC` | kW | Power of each phase |
| `currentA`, `currentB`, `currentC` | A | Current of each phase |
| `voltageA`, `voltageB`, `voltageC` | V | Voltage of each phase to neutral |
| `voltageL12`, `voltageL23`, `voltageL31` | V | Voltage between two phases |
| `importActiveEnergyT` | kWh | Energy counter of the meter, always rising |

Power is a snapshot at the full hour, not a mean. The chiller switches its compressors in steps, so the energy of an hour can differ a lot from its snapshot. That is why the energy check only flags such rows.

The file itself is never changed. Rows that fail a check are refused when it is imported.

## Sources

Each reading belongs to a source, and a model learns from exactly one.

| Source | Comes from | Differences |
|---|---|---|
| `building_meter` | Excel export | Complete. There is no live feed yet |
| `esp32` | The device, through Firebase or its SD card | Hourly means of at least 30 readings. An hour counts once its last minute or a later reading has arrived, because an outage can delay the rest of it. No energy counter and no voltages between phases. Total power is the sum of the phases. Always an hour late, because an hour has to end first |

The message format of the device is in [the contract](../contracts/README.md).

## Tables

| Table | Content |
|---|---|
| `readings` | Accepted readings, one per source and hour. Never overwritten |
| `quarantine` | Refused readings with the reason and all their values |
| `data_flags` | Notes about accepted readings that look unusual |
| `forecasts` | Each forecast with its model version, the time it was made and the delay of the readings |
| `ingest_runs` | One row per import: how many rows came, were new, were good, were refused, and how many hours are missing |
| `model_events` | Trainings, approvals and refusals with every result |
| `actual_vs_forecast` | A view that joins forecasts and readings for the dashboard |
