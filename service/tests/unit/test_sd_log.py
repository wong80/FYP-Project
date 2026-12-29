from pathlib import Path

import pandas as pd
import pytest
from chiller_forecast.adapters.sd_log import read_sd_log

from chiller_forecast.domain.validation import BatchRejectedError

SAMPLES = Path(__file__).resolve().parents[3] / "contracts" / "samples"


@pytest.mark.parametrize(
    ("name", "times"),
    [
        ("sd-log.csv", ["2026-12-31 14:00:00", "2026-12-31 14:01:00"]),
        ("legacy-sd-log.csv", ["2025-02-01 09:05:03", "2025-02-01 09:06:03"]),
    ],
)
def test_both_log_formats_are_read(name: str, times: list[str]) -> None:
    samples = read_sd_log(SAMPLES / name)
    assert list(samples.index) == [pd.Timestamp(time) for time in times]
    assert samples["activePowerA"].iloc[0] == 89120.4
    assert samples.notna().all(axis=1).tolist() == [True, False]


def test_a_row_cut_off_by_a_power_loss_does_not_spoil_the_rest(tmp_path: Path) -> None:
    text = (SAMPLES / "sd-log.csv").read_text(encoding="utf-8")
    path = tmp_path / "readings.csv"
    damaged = "1798696980,2026-12-31T14:03:00+08:00,241,240.2,41"
    path.write_bytes(text.encode() + b"\x00\xff\x00\n" + damaged.encode())
    samples = read_sd_log(path)
    assert len(samples) == 3
    assert samples.notna().all(axis=1).tolist() == [True, False, False]


def test_a_file_that_is_not_a_reading_log_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "notes.csv"
    path.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(BatchRejectedError, match="timestamp"):
        read_sd_log(path)
