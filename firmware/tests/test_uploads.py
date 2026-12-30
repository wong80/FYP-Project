import json
from collections import Counter
from itertools import pairwise

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from firmware.tests.contract import READING
from firmware.tests.simulation import Report, Simulator

DAY_OF_READINGS = 1440
OUTAGES = ("wifi all down", "internet down", "server silent", "server answers 503")
REPAIRS = "wifi all up\ninternet up\nserver recovers"


def logged_keys(report: Report) -> list[str]:
    return [row["epoch"] for row in report.readings if row["epoch"]]


@pytest.mark.proves("ADR-0008")
def test_the_key_is_the_reading_time_and_the_value_follows_the_contract(
    simulator: Simulator,
) -> None:
    report = simulator.run("meter 3 silent\nadvance 5m")
    assert list(report.database) == logged_keys(report)
    for row in report.readings:
        value = report.database[row["epoch"]]
        READING.validate(value)
        assert value["timestamp"] == row["timestamp"]
        assert {name: str(number) for name, number in value.items() if name[-1] in "12"} == {
            name: str(float(text)) for name, text in row.items() if name[-1] in "12"
        }


@pytest.mark.proves("ADR-0008")
@pytest.mark.parametrize("outage", OUTAGES)
def test_readings_from_an_outage_arrive_later_oldest_first(
    simulator: Simulator, outage: str
) -> None:
    report = simulator.run(f"advance 10m\n{outage}\nadvance 3h\n{REPAIRS}\nadvance 20m")
    keys = [int(upload["key"]) for upload in report.uploads]
    assert [str(key) for key in keys] == logged_keys(report)
    assert all(before < after for before, after in pairwise(keys))


def test_only_one_request_is_made_per_pass_of_the_main_loop(simulator: Simulator) -> None:
    report = simulator.run("wifi all down\nadvance 2h\nwifi all up\nadvance 20m")
    assert len(report.uploads) == 140
    assert max(Counter(request["pass"] for request in report.of("request")).values()) == 1


def test_a_full_queue_drops_the_oldest_readings_and_counts_them(simulator: Simulator) -> None:
    report = simulator.run("wifi all down\nadvance 25h\nwifi all up\nadvance 1h")
    keys = logged_keys(report)
    details = {event["event"]: event["detail"] for event in report.events}
    dropped = int(details["readings_dropped"])
    assert len(keys) == 26 * 60
    assert 60 <= dropped <= 63
    assert list(report.database) == keys[dropped:]
    assert "queue_full" in details


@pytest.mark.proves("ADR-0008")
def test_a_lost_reply_leads_to_a_retry_but_not_to_a_duplicate(simulator: Simulator) -> None:
    report = simulator.run("advance 3m\nserver loses_replies 2\nadvance 10m")
    assert Counter(upload["key"] for upload in report.uploads).most_common(1)[0][1] == 3
    assert not any(upload["overwrote"] for upload in report.uploads)
    assert list(report.database) == logged_keys(report)


def test_a_failing_server_is_asked_once_a_minute(simulator: Simulator) -> None:
    report = simulator.run(
        "advance 5m\nserver answers 503\nadvance 30m\nserver recovers\nadvance 5m"
    )
    refused = [request for request in report.of("request") if request["status"] == 503]
    assert 25 <= len(refused) <= 31
    assert list(report.database) == logged_keys(report)


def test_the_sign_in_is_renewed_before_it_expires(simulator: Simulator) -> None:
    report = simulator.run("advance 6h")
    statuses = Counter(request["status"] for request in report.of("request"))
    assert set(statuses) == {200, 204}
    assert 6 <= statuses[200] <= 10


def test_a_token_the_server_forgot_is_replaced(simulator: Simulator) -> None:
    report = simulator.run("advance 5m\nserver forgets_tokens\nadvance 5m")
    assert 401 in {request["status"] for request in report.of("request")}
    assert list(report.database) == logged_keys(report)


def test_a_refused_password_is_not_tried_again_and_again(simulator: Simulator) -> None:
    report = simulator.run("server refuses_password\nadvance 2h\nserver recovers\nadvance 20m")
    attempts = [request for request in report.of("request") if request["status"] == 400]
    assert 7 <= len(attempts) <= 9
    assert list(report.database) == logged_keys(report)
    failures = [event["detail"] for event in report.events if event["event"] == "upload_failed"]
    assert failures == ["sign-in 400 INVALID_LOGIN_CREDENTIALS"]


def test_credentials_with_quotes_are_sent_as_valid_json(simulator: Simulator) -> None:
    report = simulator.run("advance 2m")
    body = json.loads(next(r for r in report.of("request") if r["method"] == "POST")["body"])
    assert body == {
        "email": "device@example.com",
        "password": 'quote" and back\\slash',
        "returnSecureToken": True,
    }


@pytest.mark.parametrize(
    "url",
    [
        "https://example-meter.firebasedatabase.app",
        "https://example-meter.firebasedatabase.app/",
        "example-meter.firebasedatabase.app",
    ],
)
def test_the_database_address_may_be_written_as_the_old_library_allowed(
    simulator: Simulator, url: str
) -> None:
    assert len(simulator.run(f"secrets database_url {url}\nadvance 3m").uploads) == 3


def test_without_an_account_the_device_only_logs(simulator: Simulator) -> None:
    report = simulator.run("secrets account missing\nadvance 5m")
    assert report.of("request") == []
    assert len(report.readings) == 5


@pytest.mark.proves("ADR-0008")
@settings(deadline=None, max_examples=25)
@given(
    st.lists(
        st.tuples(st.sampled_from(OUTAGES), st.integers(1, 90), st.integers(1, 60)), max_size=5
    )
)
def test_no_reading_is_lost_reordered_or_duplicated_by_any_series_of_outages(
    simulator: Simulator, outages: list[tuple[str, int, int]]
) -> None:
    faults = [f"{fault}\nadvance {down}m\n{REPAIRS}\nadvance {up}m" for fault, down, up in outages]
    report = simulator.run("\n".join([*faults, "advance 1h"]))
    assert len(logged_keys(report)) <= DAY_OF_READINGS
    assert [upload["key"] for upload in report.uploads] == logged_keys(report)
