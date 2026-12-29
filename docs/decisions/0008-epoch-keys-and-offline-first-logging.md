# Name readings by their time and log them before uploading

- Status: accepted
- Date: 2026-12-29

## Problem

The first firmware counted its readings from 0 after every start, so a restart overwrote older readings in Firebase. It also waited for the network before it opened the SD card, so no network meant no data at all.

## Decision

- The key of a reading is the UTC epoch second at which it was taken. A minute never gets a second reading, not even after a restart or when the clock is corrected.
- A reading goes to the SD card first and then into a queue in memory. The queue holds one day. When it is full, the oldest reading leaves the queue and is counted. It is still on the card.
- Uploads use a plain HTTPS `PUT` to the key. Repeating one changes nothing, so every failed or unanswered request is simply sent again, oldest reading first, one request per pass of the main loop.
- Nothing waits forever. A missing part is skipped, reported and tried again later.
- Without a trusted time a reading has no key. It is logged with the uptime and not uploaded.

We rejected keys made by Firebase, because a retry after a lost answer would store the reading twice. We rejected a counter in flash memory, because it says nothing about the time and is lost when the board is replaced.

## Proof

```text
uv run poe test firmware/tests/test_first_firmware_defects.py firmware/tests/test_uploads.py firmware/tests/test_clock.py
```

The tests marked `ADR-0008` restart the device, cut the network, lose answers and remove the clock. One of them invents random series of outages and checks that no reading is lost, reordered or duplicated.

## Consequences

- The service can ask for "everything after this key", and importing the SD card twice is harmless.
- Restarts are safe, so a watchdog may restart a device that hangs.
- After a restart, readings that were still waiting are only on the card. Someone has to import it.
- The discontinued Firebase library is gone. The device signs in and writes with ordinary requests and checks the server's certificate.
- Revisit this if readings become more frequent than one per second.
