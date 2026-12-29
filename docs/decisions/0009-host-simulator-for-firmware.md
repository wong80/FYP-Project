# Prove firmware behaviour with a simulator on the computer

- Status: accepted
- Date: 2026-12-29

## Problem

Most firmware faults appear after hours, after a restart or during an outage. Nobody can repeat that by hand for every change, and CI has no ESP32.

## Decision

- All behaviour lives in `firmware/lib/telemetry`, which is plain C++17 and reaches the hardware only through small interfaces.
- `firmware/simulator` puts fake hardware behind the same interfaces. It reads a script such as "network down, advance 2 hours, restart" and reports what was logged, uploaded and shown. Time is simulated, so a day passes in a moment.
- The real `firmware/src/main.cpp`, its drivers and the check programs also run on the computer, against small stand-ins for the Arduino headers in `firmware/simulator/arduino`. `firmware/platformio.ini` decides which files and flags are used, as it does for the chip.
- The compiler comes from `uv sync`, so the tests run the same way on Windows, macOS, Linux and in CI. Warnings are errors, and a program with undefined behaviour is stopped.

We rejected an emulator of the whole chip, because it has no meters, clock or card and is hard to install on Windows.

## Proof

```text
uv run poe test firmware/tests
```

The tests marked `ADR-0009` run the real main program for a minute, let the watchdog restart a hanging device, and check that a warning or undefined behaviour cannot pass unnoticed.

## Consequences

- Every fault of the first firmware that a computer can show has a test.
- The stand-ins are only as right as our reading of the Arduino code. Voltage levels, timing on the wires, memory use at run time and the campus network still need the checks in [the firmware guide](../firmware.md#checks-on-the-real-hardware).
- New behaviour belongs in the library, not in the drivers.
