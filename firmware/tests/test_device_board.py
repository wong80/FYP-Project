import json
import re
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlsplit

import pytest

from firmware.tests.contract import CONTRACTS
from firmware.tests.device import INCLUDE, Board, BoardBuilder

NEW_YEARS_EVE = 1_798_696_770
RTC_SET = f"rtc {NEW_YEARS_EVE + 8 * 3600} 0"
METER_1 = "meter 33 32 240.1 41.235 8912.0"
METER_2 = "meter 26 25 239.8 401.2 86400.1"
METER_3 = "meter 13 12 241.0 398.75 85100.9"
FILLED_IN = {
    "EAP_IDENTITY": "outer@example.edu",
    "EAP_USERNAME": "inner@example.edu",
    "EAP_PASSWORD": "campus-word",
    "API_KEY": "web-key",
    "DATABASE_URL": "https://example.invalid",
    "USER_EMAIL": "device@example.edu",
    "USER_PASSWORD": "device-word",
    "ssid_private": "home",
    "password_private": "home-word",
}
CERTIFICATE = "-----BEGIN CERTIFICATE-----"


def secrets_with(values: dict[str, str]) -> str:
    text = (INCLUDE / "secrets.example.h").read_text(encoding="utf-8")
    for name, value in values.items():
        text, count = re.subn(rf'(#define {name}) ".*"', rf'\1 "{value}"', text)
        assert count == 1, name
    return text


@pytest.fixture(scope="session")
def three_phase(boards: BoardBuilder) -> Board:
    extra = f'\n#define WIFI_CA_CERTIFICATE "{CERTIFICATE}"\n'
    return boards.flash("three_phase", secrets=secrets_with(FILLED_IN) + extra)


@pytest.fixture(scope="session")
def single_phase(boards: BoardBuilder) -> Board:
    return boards.flash("single_phase", secrets=secrets_with(FILLED_IN))


@pytest.fixture(scope="session")
def unconfigured(boards: BoardBuilder) -> Board:
    return boards.flash("three_phase", "-DMETER3_RX_PIN=14")


def test_three_phase_reads_one_meter_on_each_serial_port(three_phase: Board) -> None:
    assert three_phase.run().about("uart0 begin", "uart1 begin", "uart2 begin") == [
        "uart0 begin 9600 rx=33 tx=32",
        "uart1 begin 9600 rx=26 tx=25",
        "uart2 begin 9600 rx=13 tx=12",
    ]


def test_console_never_writes_to_the_bus_of_meter_1(three_phase: Board) -> None:
    log = three_phase.run(RTC_SET, METER_1, "network eduroam", "screen", seconds=180)
    assert log.about("uart0 text") == []
    assert log.about("uart0 begin") == ["uart0 begin 9600 rx=33 tx=32"]


def test_system_messages_are_silenced_before_the_meters_start(three_phase: Board) -> None:
    texts = [line.text for line in three_phase.run().lines]
    assert texts.index("log level * 0") < texts.index("uart0 begin 9600 rx=33 tx=32")


def test_error_messages_of_the_core_stay_off_the_bus_of_meter_1(three_phase: Board) -> None:
    assert three_phase.run().about("uart0 debug") == ["uart0 debug 0"]


def test_single_phase_has_exactly_one_meter_and_a_console(single_phase: Board) -> None:
    log = single_phase.run(RTC_SET, METER_1, seconds=60)
    assert log.about("uart1 begin", "uart2 begin") == ["uart1 begin 9600 rx=33 tx=32"]
    assert log.about("uart0 begin") == ["uart0 begin 115200 rx=-1 tx=-1"]
    assert any("boot" in text for text in log.about("uart0 text"))


def test_no_hardware_is_touched_before_setup(three_phase: Board, single_phase: Board) -> None:
    assert three_phase.run().before_setup() == []
    assert single_phase.run().before_setup() == []


def test_receive_pin_of_meter_3_can_be_changed_with_a_build_flag(unconfigured: Board) -> None:
    assert unconfigured.run().about("uart2 begin") == ["uart2 begin 9600 rx=14 tx=12"]


def test_card_clock_and_screen_use_the_wired_pins(three_phase: Board) -> None:
    log = three_phase.run("screen")
    assert log.about("i2c begin") == ["i2c begin data=17 clock=16 100000"]
    assert log.about("spi begin")[0] == "spi begin clock=18 miso=19 mosi=23 select=5"
    assert log.about("sd mount")[0] == "sd mount select=5 at /sd"
    assert log.about("screen begin") == ["screen begin 60"]


@pytest.mark.proves("ADR-0009")
def test_a_minute_is_measured_uploaded_and_shown(three_phase: Board) -> None:
    log = three_phase.run(
        RTC_SET, METER_1, METER_2, METER_3, "network eduroam", "screen", seconds=60
    )
    (put,) = log.about("http PUT")
    method, url, body = put.removeprefix("http ").split(" ", 2)
    stored = NEW_YEARS_EVE + 30
    assert method == "PUT"
    assert url == (
        f"https://example.invalid/UsersData/device-uid/readings/{stored}.json"
        "?auth=token-1&print=silent"
    )
    assert json.loads(body)["voltage1"] == 240.1
    assert json.loads(body)["current3"] == 398.75
    assert "1: 240.1V" in log.about("screen |")[-1]


def permissions(rules: dict[str, Any], *path: str) -> Iterator[tuple[str, tuple[str, ...]]]:
    for name, rule in rules.items():
        if name.startswith("."):
            yield name, path
        else:
            yield from permissions(rule, *path, name)


def test_the_database_rules_open_only_the_address_of_a_reading(three_phase: Board) -> None:
    log = three_phase.run(RTC_SET, METER_1, METER_2, METER_3, "network eduroam", seconds=60)
    (put,) = log.about("http PUT")
    address = urlsplit(put.split(" ")[2]).path.removesuffix(".json").split("/")[1:]
    text = (CONTRACTS / "firebase-rules.json").read_text(encoding="utf-8")
    [(permission, path)] = permissions(json.loads(text)["rules"])
    assert permission == ".write"
    assert path == ("UsersData", "$device", "readings", "$epoch")
    assert [address[0], address[2], len(address)] == [path[0], path[2], len(path)]


def test_a_silent_meter_leaves_no_numbers_from_the_meter_library(three_phase: Board) -> None:
    log = three_phase.run(RTC_SET, METER_1, METER_3, "network eduroam", seconds=60)
    (put,) = log.about("http PUT")
    reading = json.loads(put.split(" ", 3)[3])
    assert "voltage1" in reading
    assert "voltage3" in reading
    assert not {"voltage2", "current2", "power2"} & reading.keys()


def test_old_bytes_on_the_meter_bus_are_dropped_before_asking(three_phase: Board) -> None:
    log = three_phase.run(RTC_SET, METER_1, "stale 0 7", "stale 1 3", seconds=60)
    assert log.about("meter reads a stale reply") == []


def test_first_question_waits_until_the_meter_library_has_a_fresh_cache(
    three_phase: Board,
) -> None:
    assert three_phase.run(METER_1).about("meter read too early") == []


def test_enterprise_login_uses_the_old_secrets_and_the_whole_certificate(
    three_phase: Board,
) -> None:
    log = three_phase.run("network eduroam", seconds=5)
    assert log.about("wifi enterprise eduroam") == [
        "wifi enterprise eduroam outer@example.edu inner@example.edu campus-word"
    ]
    assert log.about("wifi certificate") == [
        f"wifi certificate of {len(CERTIFICATE) + 1} bytes ends with 0"
    ]


def test_without_a_certificate_the_enterprise_login_still_happens(single_phase: Board) -> None:
    log = single_phase.run("network eduroam", seconds=5)
    assert log.about("wifi certificate") == []
    assert len(log.about("wifi enterprise eduroam")) == 1


def test_private_network_is_joined_without_the_enterprise_login(three_phase: Board) -> None:
    log = three_phase.run("network home", RTC_SET, METER_1, seconds=90)
    joins = log.about("wifi enterprise", "wifi personal")
    assert joins[-2:] == ["wifi enterprise off", "wifi personal home home-word"]
    assert len(log.about("http PUT")) >= 1


def test_wifi_settings_are_never_written_to_flash(three_phase: Board) -> None:
    texts = [line.text for line in three_phase.run(seconds=5).lines]
    joined = next(i for i, text in enumerate(texts) if text.startswith("wifi enterprise"))
    assert texts.index("wifi persistent 0") < joined


def test_https_checks_certificates_and_gives_up_in_bounded_time(three_phase: Board) -> None:
    log = three_phase.run()
    assert log.about("tls bundle") == ["tls bundle 1"]
    assert log.about("tls handshake timeout") == ["tls handshake timeout 10"]


def test_a_reply_without_a_body_is_not_waited_for(three_phase: Board) -> None:
    log = three_phase.run(RTC_SET, METER_1, "network eduroam", seconds=120)
    assert log.about("http PUT") != []
    assert log.about("http waits") == []


def test_network_time_sets_a_clock_that_lost_power(three_phase: Board) -> None:
    log = three_phase.run("rtc 0 1", f"ntp {NEW_YEARS_EVE}", "network eduroam", METER_1, seconds=90)
    assert log.about("ntp start") == ["ntp start offset=0"]
    (rtc_set,) = log.about("rtc set")
    assert re.fullmatch(r"rtc set 2026-12-31T13:59:3\d\+08:00", rtc_set)
    assert len(log.about("http PUT")) == 1


def test_failed_reads_of_the_clock_never_change_the_time(three_phase: Board) -> None:
    log = three_phase.run(
        RTC_SET, "rtc_reads_fail_from 1800", METER_1, "network eduroam", seconds=3 * 3600
    )
    keys = [int(key) for put in log.about("http PUT") for key in re.findall(r"/(\d+)\.json", put)]
    assert keys == [NEW_YEARS_EVE + 30 + 60 * minute for minute in range(180)]
    assert log.about("rtc set") == []


def test_a_clock_that_cannot_be_read_is_not_trusted(three_phase: Board) -> None:
    log = three_phase.run(RTC_SET, "rtc_reads_fail_from 0", METER_1, "screen", seconds=5)
    assert "CLOCK NOT SET" in log.about("screen |")[-1]


def test_a_stalled_loop_restarts_the_device(three_phase: Board) -> None:
    log = three_phase.run(METER_1, seconds=30)
    assert log.about("watchdog") == ["watchdog 120 restarts=1", "watchdog watches this task"]
    (summary,) = log.about("finished")
    passes, feeds = (int(number) for number in re.findall(r"\d+", summary))
    assert feeds >= passes > 100


def test_loop_task_has_room_for_an_encrypted_connection(three_phase: Board) -> None:
    assert three_phase.run().about("stack") == ["stack 16384"]


def test_reset_reason_is_reported(single_phase: Board) -> None:
    boot = next(text for text in single_phase.run().about("uart0 text") if "boot" in text)
    assert "brownout" in boot


def test_the_template_alone_means_nothing_is_configured(unconfigured: Board) -> None:
    log = unconfigured.run(RTC_SET, METER_1, "network eduroam", "screen", seconds=120)
    assert log.about("wifi enterprise", "wifi personal", "http") == []
    assert "upload off" in log.about("screen |")[-1]


def test_an_open_private_network_needs_no_password(boards: BoardBuilder) -> None:
    secrets = secrets_with(FILLED_IN | {"EAP_PASSWORD": "REDACTED", "password_private": ""})
    log = boards.flash("single_phase", secrets=secrets).run("network home", seconds=10)
    assert log.about("wifi enterprise eduroam") == []
    assert log.about("wifi personal") == ["wifi personal home (open)"]


def test_real_secrets_of_the_developer_never_reach_a_host_test(three_phase: Board) -> None:
    assert three_phase.include != INCLUDE
    assert sorted(path.name for path in three_phase.include.iterdir()) == [
        "pins.h",
        "secrets.example.h",
        "secrets.h",
    ]
    assert "campus-word" in (three_phase.include / "secrets.h").read_text(encoding="utf-8")
