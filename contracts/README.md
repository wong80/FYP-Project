# Device to service contract

The ESP32 firmware writes these formats and the forecasting service reads them. Both sides are tested against the files in this folder, so a change here has to work on both sides in the same commit.

## Firebase

Each reading is stored at `/UsersData/<uid>/readings/<key>`.

- **Key:** the reading time in whole UTC epoch seconds. Keys sort by time, so the service can ask only for new readings. A reboot can't overwrite older readings, and sending a reading twice is harmless.
- **Value:** described by [esp32-reading.schema.json](esp32-reading.schema.json). `timestamp` is the same instant in Malaysian time.
- **Silent meter:** its three fields are left out. The other phases are still sent.
- **Single-phase device:** the same format with phase 1 only.
- **Access:** [firebase-rules.json](firebase-rules.json) lets a device store its own readings and nothing else. The service reads as administrator, so these rules don't apply to it.

| Sample | Shows |
|---|---|
| [three-phase.json](samples/three-phase.json) | Two complete readings |
| [meter-2-silent.json](samples/meter-2-silent.json) | Phase 2 did not answer |
| [single-phase.json](samples/single-phase.json) | The single-phase device |
| [legacy-three-phase.json](samples/legacy-three-phase.json) | What the first firmware wrote: counting keys, numbers as text and unpadded `d/m/Y H:M:S` times. The service still reads it. |

## SD card

The device appends every reading to `/readings.csv`, online or not. [sd-log.csv](samples/sd-log.csv) shows the header and three rows: a normal reading, one with a silent meter, and one taken before the clock was set. A row without a time is kept for diagnosis and is not imported.

The first firmware wrote [legacy-sd-log.csv](samples/legacy-sd-log.csv) and started the file again at every boot. The service imports both formats.

| Column | Unit |
|---|---|
| `epoch` | UTC epoch seconds |
| `timestamp` | Malaysian time |
| `uptime_s` | Seconds since the device started |
| `voltage1` to `voltage3` | V |
| `current1` to `current3` | A |
| `power1` to `power3` | W |
