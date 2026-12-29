from firmware.tests.simulation import Report, Simulator


def named(report: Report, name: str) -> list[dict[str, str]]:
    return [event for event in report.events if event["event"] == name]


def test_every_start_is_recorded_with_its_reason(simulator: Simulator) -> None:
    report = simulator.run("advance 3m\nreboot brownout\nadvance 3m")
    assert [(event["epoch"], event["detail"]) for event in named(report, "boot")] == [
        ("1798696770", "power_on"),
        ("1798696950", "brownout"),
    ]


def test_events_without_a_clock_keep_their_uptime(simulator: Simulator) -> None:
    report = simulator.run("rtc missing\nntp down\nadvance 2m")
    (boot,) = named(report, "boot")
    assert (boot["epoch"], boot["timestamp"], boot["uptime_s"]) == ("", "", "0")
    assert named(report, "clock_not_set")[0]["detail"] == "rtc missing"


def test_events_wait_for_the_card_and_keep_their_time(simulator: Simulator) -> None:
    report = simulator.run(
        "card missing\nadvance 5m\nwifi all down\nadvance 5m\ncard present\nadvance 2m"
    )
    (lost,) = named(report, "network_down")
    assert lost["epoch"] == str(1_798_696_770 + 300)
    assert [event["event"] for event in report.events][:3] == ["boot", "clock_set", "card_failed"]


def test_waiting_events_are_bounded_and_the_loss_is_counted(simulator: Simulator) -> None:
    flapping = "wifi all down\nadvance 2m\nwifi all up\nadvance 2m\n" * 40
    report = simulator.run(f"card missing\n{flapping}card present\nadvance 5m")
    (loss,) = named(report, "events_dropped")
    assert int(loss["detail"]) >= 20
    assert len(report.events) <= 40


def test_a_meter_that_stops_answering_is_recorded_once(simulator: Simulator) -> None:
    report = simulator.run("advance 3m\nmeter 2 silent\nadvance 1h\nmeter 2 answers\nadvance 3m")
    kinds = [
        (event["event"], event["detail"]) for event in report.events if "meter" in event["event"]
    ]
    assert kinds == [("meter_silent", "2"), ("meter_answering", "2")]


def test_a_failing_upload_is_recorded_once_with_its_cause(simulator: Simulator) -> None:
    report = simulator.run(
        "advance 3m\nserver answers 503\nadvance 8m\nserver recovers\nadvance 5m"
    )
    kinds = [
        (event["event"], event["detail"]) for event in report.events if "upload" in event["event"]
    ]
    assert kinds == [("upload_failed", "reading 503"), ("upload_recovered", "")]


def test_a_quiet_day_writes_only_a_few_events(simulator: Simulator) -> None:
    assert len(simulator.run("advance 1d").events) <= 3


def test_a_single_phase_device_also_prints_to_the_console(simulator: Simulator) -> None:
    printed = [
        line["text"] for line in simulator.run("device single_phase\nadvance 2m").of("console")
    ]
    assert any("boot,power_on" in line for line in printed)
    assert any(line.startswith("1798696800,") for line in printed)


def test_a_three_phase_device_never_touches_the_console(simulator: Simulator) -> None:
    assert simulator.run("card missing\nadvance 10m").of("console") == []
