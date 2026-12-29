import pytest

from firmware.tests.simulation import Simulator

LARGE_LIMIT = 10
SMALL_LIMIT = 21


def test_three_phases_show_their_voltages(simulator: Simulator) -> None:
    report = simulator.run("meter 2 silent\nadvance 2m")
    assert report.pages[-1] == [
        "1: 240.1V",
        "2: ---",
        "3: 241.0V",
        "14:01 eduroam",
        "SD ok queue 0",
    ]


def test_one_phase_shows_voltage_current_and_power(simulator: Simulator) -> None:
    report = simulator.run("device single_phase\nwifi eduroam down\nadvance 2m")
    assert report.pages[-1] == [
        "240.1V",
        "412.345A",
        "89120.4W",
        "14:01 private",
        "SD ok queue 0",
    ]


def test_the_first_values_appear_at_once(simulator: Simulator) -> None:
    report = simulator.run("advance 1s")
    assert report.pages[0][:3] == ["1: 240.1V", "2: 239.8V", "3: 241.0V"]


def test_the_page_tells_what_is_wrong(simulator: Simulator) -> None:
    report = simulator.run("rtc missing\nwifi all down\ncard missing\nadvance 5m")
    assert report.pages[-1][3:] == ["CLOCK NOT SET offline", "SD ERROR queue 0"]


def test_waiting_readings_are_counted(simulator: Simulator) -> None:
    report = simulator.run("wifi all down\nadvance 12m")
    assert report.pages[-1][3:] == ["14:11 offline", "SD ok queue 12"]


def test_a_device_without_an_account_says_so(simulator: Simulator) -> None:
    report = simulator.run("secrets account missing\nadvance 2m")
    assert report.pages[-1][4] == "SD ok upload off"


def test_a_screen_connected_later_is_used(simulator: Simulator) -> None:
    report = simulator.run(
        "screen missing\nrtc missing\nntp down\nadvance 5m\nscreen present\nadvance 90s"
    )
    assert report.pages


@pytest.mark.parametrize("device", ["three_phase", "single_phase"])
def test_every_line_fits_on_the_screen(simulator: Simulator, device: str) -> None:
    report = simulator.run(
        f"device {device}\nmeter 1 answers 999.9 9999.999 9999999.9\nwifi all down\n"
        "advance 25h\ncard missing\nadvance 5m"
    )
    assert report.pages
    for *large, first, second in report.pages:
        assert max(len(line) for line in large) <= LARGE_LIMIT
        assert max(len(first), len(second)) <= SMALL_LIMIT
