from firmware.tests.simulation import Report, Simulator


def network_events(report: Report) -> list[tuple[str, str]]:
    return [
        (event["event"], event["detail"])
        for event in report.events
        if event["event"].startswith("network_")
    ]


def joins(report: Report) -> list[str]:
    return [join["network"] for join in report.of("join")]


def test_eduroam_is_tried_first(simulator: Simulator) -> None:
    report = simulator.run("advance 5m")
    assert joins(report) == ["eduroam"]
    assert network_events(report) == [("network_up", "eduroam")]


def test_the_private_network_is_the_fallback(simulator: Simulator) -> None:
    report = simulator.run("wifi eduroam down\nadvance 5m")
    assert joins(report) == ["eduroam", "private"]
    assert network_events(report) == [("network_up", "private")]
    assert len(report.uploads) == 5


def test_both_networks_are_retried_with_a_pause(simulator: Simulator) -> None:
    report = simulator.run("wifi all down\nadvance 10m")
    assert joins(report) == ["eduroam", "private"] * 5


def test_a_lost_connection_is_replaced_starting_with_eduroam(simulator: Simulator) -> None:
    report = simulator.run(
        "wifi eduroam down\nadvance 5m\nwifi private down\nwifi eduroam up\nadvance 5m"
    )
    assert network_events(report) == [
        ("network_up", "private"),
        ("network_down", "private"),
        ("network_up", "eduroam"),
    ]


def test_a_network_that_leads_nowhere_is_replaced_after_ten_minutes(simulator: Simulator) -> None:
    report = simulator.run("wifi eduroam leads_nowhere\nadvance 20m")
    assert joins(report) == ["eduroam", "private"]
    assert len(report.uploads) == 20


def test_only_configured_networks_are_joined(simulator: Simulator) -> None:
    only_private = simulator.run("secrets eduroam missing\nadvance 5m")
    none = simulator.run("secrets eduroam missing\nsecrets private missing\nadvance 5m")
    assert joins(only_private) == ["private"]
    assert joins(none) == []
    assert len(none.readings) == 5
