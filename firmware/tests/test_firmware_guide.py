import re

import pytest

from firmware.tests.host_build import FIRMWARE, library_sources
from firmware.tests.simulation import Simulator

GUIDE = FIRMWARE.parent / "docs" / "firmware.md"


@pytest.fixture(scope="module")
def guide() -> str:
    return GUIDE.read_text(encoding="utf-8")


def wired_pins() -> dict[str, list[int]]:
    text = (FIRMWARE / "include" / "pins.h").read_text(encoding="utf-8")
    text = re.sub(r"\{METER3_RX_PIN", "{" + re.findall(r"METER3_RX_PIN (\d+)", text)[0], text)
    wires = re.findall(r"constexpr \w+ (\w+)\{([\d, ]+)\};", text)
    return {name: [int(number) for number in numbers.split(",")] for name, numbers in wires}


def table_rows(text: str, columns: int) -> list[tuple[str, ...]]:
    pattern = r"^\| " + r" \| ".join([r"([^|]+?)"] * columns) + r" \|$"
    return re.findall(pattern, text, re.MULTILINE)


def section(text: str, title: str) -> str:
    return text.split(f"\n## {title}\n")[1].split("\n## ")[0]


def test_the_wiring_table_names_the_pins_the_firmware_uses(guide: str) -> None:
    pins = wired_pins()
    signals = {
        "Meter 1": ("RX", "TX"),
        "Meter 2": ("RX", "TX"),
        "Meter 3": ("RX", "TX"),
        "Clock and screen": ("SDA", "SCL"),
        "SD card": ("SCK", "MISO", "MOSI", "CS"),
    }
    expected = [
        (part, signal, str(pin))
        for (part, names), wires in zip(signals.items(), pins.values(), strict=True)
        for signal, pin in zip(names, wires, strict=True)
    ]
    rows = table_rows(section(guide, "Wiring"), 3)
    assert [row for row in rows if row[2].isdigit()] == expected


def test_the_pins_the_owner_has_to_check_are_named(guide: str) -> None:
    checks = section(guide, "Checks on the real hardware")
    assert "`METER3_RX_PIN`" in checks
    assert "GPIO14" in checks
    assert "GPIO12" in checks


def test_the_check_of_network_time_can_tell_whether_it_works(
    guide: str, simulator: Simulator
) -> None:
    checks = section(guide, "Checks on the real hardware")
    (event,) = re.findall(r"one minute fast.+?`(\w+)` row", checks)
    reports = [simulator.run(f"rtc fast 1m\nntp {state}\nadvance 10m") for state in ("up", "down")]
    assert [event in {row["event"] for row in report.events} for report in reports] == [True, False]


def test_the_guide_asks_for_one_account_per_device(guide: str, simulator: Simulator) -> None:
    devices = ("three_phase", "single_phase")
    keys = [set(simulator.run(f"device {device}\nadvance 5m").database) for device in devices]
    assert keys[0] == keys[1]
    assert "its own Firebase account" in section(guide, "First flash on Windows")


def test_the_screen_example_is_a_page_the_device_shows(guide: str, simulator: Simulator) -> None:
    (example,) = re.findall(r"```text\n(.+?)```", section(guide, "What the screen shows"), re.S)
    assert example.splitlines() == simulator.run("advance 3m").pages[-1]


def test_the_guide_explains_events_that_exist(guide: str) -> None:
    code = "".join(path.read_text(encoding="utf-8") for path in library_sources())
    explained = [name.strip("`") for name, _ in table_rows(section(guide, "SD card files"), 2)]
    events = [name for name in explained if re.fullmatch(r"[a-z]+(_[a-z]+)*", name)]
    assert len(events) > 10
    assert [name for name in events if f'"{name}"' not in code] == []
