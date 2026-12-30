# Firmware

The ESP32 reads the power meters once a minute. It writes every reading to the SD card first and then sends it to Firebase. Logging never waits for the network, the clock, the screen or the card.

There are two devices in one project, `firmware/platformio.ini`:

- `three_phase` reads three meters. This is the default.
- `single_phase` reads one meter.

Three small check programs test one part at a time: `check_meters`, `check_screen_clock` and `check_sd_card`.

The formats on the card and in Firebase are described in [the contract](../contracts/README.md). The reasons for the design are in decisions [0008](decisions/0008-epoch-keys-and-offline-first-logging.md) and [0009](decisions/0009-host-simulator-for-firmware.md).

## Wiring

Connect RX of the ESP32 to TX of the meter, and TX of the ESP32 to RX of the meter.

| Part | Signal | GPIO |
|---|---|---|
| Meter 1 | RX | 33 |
| Meter 1 | TX | 32 |
| Meter 2 | RX | 26 |
| Meter 2 | TX | 25 |
| Meter 3 | RX | 13 |
| Meter 3 | TX | 12 |
| Clock and screen | SDA | 17 |
| Clock and screen | SCL | 16 |
| SD card | SCK | 18 |
| SD card | MISO | 19 |
| SD card | MOSI | 23 |
| SD card | CS | 5 |

The single-phase device uses the pins of meter 1. All pins are set in `firmware/include/pins.h`.

Meter 3 needs your attention: see [the checks](#checks-on-the-real-hardware).

## First flash on Windows

Run everything in PowerShell from the repository root.

1. Install [uv](https://docs.astral.sh/uv/) and connect the ESP32 with a USB data cable. If Windows shows no COM port, install the driver for the USB chip on your board.

2. Install the tools and create your credentials file:

    ```powershell
    uv sync
    Copy-Item firmware/include/secrets.example.h firmware/include/secrets.h
    ```

    Fill in `secrets.h`. If you already have one from the old firmware, copy that file here instead. It works unchanged. Git ignores it. A value that is still `REDACTED` means "not used", so you can leave out eduroam, the private network or Firebase. Give each device its own Firebase account. Two devices with the same account overwrite each other's readings, because the key of a reading is only its time.

3. Check the parts one at a time. Each command flashes a check program and shows its output. Stop with Ctrl+C.

    ```powershell
    uv run poe firmware-build -e check_meters -t upload -t monitor
    uv run poe firmware-build -e check_sd_card -t upload -t monitor
    uv run poe firmware-build -e check_screen_clock -t upload -t monitor
    ```

    In `check_screen_clock` you can type the Malaysian time, for example `2026-12-29 14:05:00`, to set the clock.

4. Flash the device:

    ```powershell
    uv run poe firmware-build -t upload
    ```

    For the single-phase device add `-e single_phase`.

The first build downloads the ESP32 toolchain, so it takes longer. PlatformIO, the ESP32 platform and all libraries have fixed versions.

**Recommended:** ask the IT department for the CA certificate of eduroam and add it to `secrets.h` as `WIFI_CA_CERTIFICATE`. Without it the device cannot tell the real eduroam from a fake one.

```cpp
#define WIFI_CA_CERTIFICATE \
  "-----BEGIN CERTIFICATE-----\n" \
  "first line of the certificate\n" \
  "last line of the certificate\n" \
  "-----END CERTIFICATE-----\n"
```

## What the screen shows

```text
1: 240.1V
2: 239.8V
3: 241.0V
14:02 eduroam
SD ok queue 0
```

- The large lines are the voltages of the three phases. The single-phase device shows voltage, current and power.
- `---` means the meter did not answer.
- The time is followed by the network in use: `eduroam`, `private` or `offline`.
- `CLOCK NOT SET` means the device does not know the time. It still logs, but it uploads nothing until the clock is set.
- `SD ERROR` means the card is missing, full or broken. The device tries again every minute.
- `queue` is the number of readings waiting for upload.
- `upload off` means there is no Firebase account in `secrets.h`.

The three-phase device prints nothing over USB, because meter 1 uses that serial port. The single-phase device prints its events.

## SD card files

- `/readings.csv` has one row per minute. The device only adds rows and never rewrites the file.
- `/events.csv` tells what happened to the device.
- `/log.csv` comes from the old firmware. The new firmware never touches it.

| Event | Meaning |
|---|---|
| `boot` | The device started. The detail is the reason, such as `power_on`, `brownout` or `task_watchdog`. |
| `clock_not_set` | The clock chip is missing or lost its power. |
| `clock_set` | The time is known now, from the clock chip (`rtc`) or the network (`ntp`). |
| `clock_corrected` | The time was wrong by this much. |
| `network_up` | Connected to this network. |
| `network_down` | The connection was lost. |
| `upload_failed` | Firebase could not be reached or refused the request. |
| `upload_recovered` | Uploads work again. |
| `queue_full` | Too many readings are waiting. The oldest ones are dropped from the queue but stay on the card. |
| `readings_dropped` | This many readings are only on the card. |
| `card_failed` | The card could not be written. |
| `card_recovered` | The card works again. The detail says how many readings it missed. |
| `events_dropped` | This many events were lost while the card failed. |
| `meter_silent` | This meter stopped answering. |
| `meter_answering` | This meter answers again. |

## Recovering data after an outage

You usually do nothing. The device keeps the last 1,440 readings, one day, in memory and sends them oldest first when the network returns.

Readings are only on the card when the network was away for more than a day, or when the device restarted while readings were waiting. To get them:

1. Switch the device off, take out the card and copy `readings.csv`. Don't edit the original.
2. [Import the copy](runbook.md#import-readings) into the forecasting service with `chiller ingest-sd-log`. Importing a reading twice is harmless, because its key is its time.

Rows without a time are not imported. You can date them yourself if `events.csv` has a `clock_set` row after them and no `boot` row in between: the row's `epoch` is the `epoch` of `clock_set`, minus its `uptime_s`, plus the `uptime_s` of the row.

## Upgrading from the old firmware

- **Folders:** after `git pull`, the folders `Single Phase System` and `Three Phase System` hold only files that were never in git, such as your `secrets.h` with real passwords. Copy the one of your device to `firmware/include`, look through the rest, then delete both folders.
- **Firebase:** readings go to the same place, but their keys are now times instead of 0, 1, 2 and so on. Old entries stay where they are. Numbers are stored as numbers, and a silent meter is left out instead of being sent as `nan`.
- **Single phase:** the fields are now `voltage1`, `current1` and `power1` instead of `voltage`, `current` and `power`.
- **Card:** new rows go to `/readings.csv`. In the old `/log.csv` of the single-phase device the titles of voltage and current are swapped.
- **Clock:** a clock chip that was already set keeps its time. One that was never set shows `CLOCK NOT SET` until the first network time arrives.
- **Restarts:** the old three-phase firmware erased its log at every start. Copy `/log.csv` from the card before you go back to an old version.

## Checks on the real hardware

These points cannot be tested without the device. Do them once.

1. **Receive pin of meter 3.** The old code used GPIO13, but the old wiring notes said GPIO14. The firmware keeps GPIO13. Run `check_meters`: it tries both pins and prints which one answers. If it is GPIO14, change the default of `METER3_RX_PIN` in `firmware/include/pins.h`.
2. **Transmit pin of meter 3.** GPIO12 also selects the flash voltage when the ESP32 starts. If the meter pulls it high at that moment, the device does not start. Connect all meters and switch the device off and on ten times. If it ever fails to start, move this wire to another free pin, such as GPIO27, and change `meter3` in `firmware/include/pins.h`.
3. **Range of the meters.** A PZEM-004T measures at most 100 A. In [the building data](evidence.md#the-dataset) each phase carries several hundred amperes on average. The firmware stores what the meter says and applies no factor. Compare one reading with a clamp meter, and find out whether the current transformers need a factor.
4. **Networks.** Check that the screen shows `eduroam`. To see whether network time arrives, set the clock one minute fast with `check_screen_clock` and flash the device again. Then `events.csv` must have a `clock_corrected` row. With a clock that is right the device writes no such row. If the campus blocks network time, set the clock with `check_screen_clock` and check it every few months.
5. **Outage.** Switch the network off for ten minutes. The queue on the screen must grow by one each minute and go back to 0 afterwards. All ten readings must be in Firebase.
6. **Card.** Take the card out for two minutes and put it back. The screen must show `SD ERROR` and then `SD ok`.
