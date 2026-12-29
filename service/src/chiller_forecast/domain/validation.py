from dataclasses import dataclass
from typing import Self

import numpy as np
import pandas as pd

from chiller_forecast.config import ValidationConfig
from chiller_forecast.domain.clock import HOUR, hourly_range
from chiller_forecast.domain.columns import (
    ENERGY,
    INDEX,
    LINE_VOLTAGES,
    PHASE_CURRENTS,
    PHASE_POWERS,
    PHASE_VOLTAGES,
    READING_COLUMNS,
    REQUIRED,
    TARGET,
)

FUTURE = "future_timestamp"
CONTRADICTION = "conflicting_duplicate"
NORMAL_DEVIATIONS_PER_MAD = 1.4826


class BatchRejectedError(ValueError):
    pass


def empty_readings() -> pd.DataFrame:
    index = pd.DatetimeIndex([], name=INDEX)
    return pd.DataFrame(index=index, columns=list(READING_COLUMNS), dtype=float)


@dataclass(frozen=True)
class History:
    accepted: pd.DataFrame
    rejected: pd.DataFrame

    @classmethod
    def of(cls, accepted: pd.DataFrame | None = None, rejected: pd.DataFrame | None = None) -> Self:
        return cls(
            empty_readings() if accepted is None else accepted,
            empty_readings() if rejected is None else rejected,
        )

    def received(self) -> pd.DataFrame:
        latest = self.rejected[~self.rejected.index.duplicated(keep="last")]
        return _merged(latest[list(READING_COLUMNS)], self.accepted)


@dataclass(frozen=True)
class Verdict:
    clean: pd.DataFrame
    quarantine: pd.DataFrame
    flags: pd.DataFrame
    gaps: pd.DataFrame

    @property
    def gap_hours(self) -> int:
        return int(self.gaps["missing_hours"].sum())


def unseen(batch: pd.DataFrame, history: History) -> pd.DataFrame:
    fresh = batch[~batch.index.isin(history.accepted.index)]
    contradicted = history.rejected["reason"] == CONTRADICTION
    possible = fresh[~_known(fresh, history.rejected[~contradicted])]
    hours = pd.DatetimeIndex(possible.index)
    known = pd.Series(_known(possible, history.rejected[contradicted]))
    versions = _row_hashes(possible).reset_index(drop=True).groupby(hours).transform("nunique")
    same_contradiction = known.groupby(hours).transform("all") & (versions > 1)
    return possible[~same_contradiction.to_numpy(dtype=bool)]


def validate(
    batch: pd.DataFrame, *, history: History, now: pd.Timestamp, config: ValidationConfig
) -> Verdict:
    frame, conflicting = _split_duplicates(conform(batch))
    failures = _failures(frame, _merged(history.received(), frame), now, config)
    failed = failures.any(axis=1)
    names = failures.columns.to_numpy()
    reasons = [";".join(names[row]) for row in failures[failed].to_numpy(dtype=bool)]
    quarantine = _stack(
        frame[failed].assign(reason=reasons),
        conflicting.assign(reason=CONTRADICTION),
    ).sort_index(kind="stable")
    clean = frame[~failed]
    accepted = _merged(history.accepted, clean)
    flags = pd.concat(
        [
            _energy_rate_flags(accepted, clean.index, config),
            _spike_flags(accepted, clean.index, config),
        ]
    )
    return Verdict(
        clean=clean,
        quarantine=quarantine,
        flags=flags.sort_values([INDEX, "check"]).reset_index(drop=True),
        gaps=find_gaps(accepted.index, clean.index),
    )


def completeness(index: pd.Index, start: pd.Timestamp, end: pd.Timestamp) -> float:
    expected = hourly_range(start.ceil(HOUR), end)
    return float(expected.isin(index).mean()) if len(expected) else 0.0


def find_gaps(accepted: pd.Index, arrived: pd.Index) -> pd.DataFrame:
    before, after = pd.DatetimeIndex(accepted[:-1]), pd.DatetimeIndex(accepted[1:])
    ends_here = np.asarray(after - before > HOUR) & after.isin(arrived)
    start, end = before[ends_here] + HOUR, after[ends_here] - HOUR
    return pd.DataFrame(
        {
            "gap_start": start,
            "gap_end": end,
            "missing_hours": np.asarray((end - start) / HOUR + 1).astype(int),
        }
    )


def _merged(earlier: pd.DataFrame, frame: pd.DataFrame) -> pd.DataFrame:
    kept = earlier[~earlier.index.isin(frame.index)]
    return _stack(kept, frame).sort_index(kind="stable")


def _stack(*frames: pd.DataFrame) -> pd.DataFrame:
    filled = [frame for frame in frames if len(frame)]
    return pd.concat(filled) if filled else frames[0]


def _known(frame: pd.DataFrame, earlier: pd.DataFrame) -> np.ndarray:
    return _row_hashes(frame).isin(_row_hashes(earlier)).to_numpy(dtype=bool)


def _row_hashes(frame: pd.DataFrame) -> pd.Series:
    values = frame[list(READING_COLUMNS)].astype(float)
    same_unit = values.set_axis(pd.DatetimeIndex(frame.index).as_unit("us"))
    return pd.util.hash_pandas_object(same_unit)


def conform(batch: pd.DataFrame) -> pd.DataFrame:
    missing = [name for name in READING_COLUMNS if name not in batch.columns]
    if missing:
        raise BatchRejectedError(f"missing columns: {', '.join(missing)}")
    if not isinstance(batch.index, pd.DatetimeIndex):
        raise BatchRejectedError("rows must be indexed by timestamps")
    if batch.index.tz is not None:
        raise BatchRejectedError("timestamps must be local time without a time zone")
    if batch.index.hasnans:
        without_time = int(np.isnat(batch.index.to_numpy()).sum())
        raise BatchRejectedError(f"{without_time} row(s) have no timestamp")
    columns = {}
    for name in READING_COLUMNS:
        try:
            columns[name] = batch[name].astype(float).to_numpy()
        except (TypeError, ValueError) as error:
            raise BatchRejectedError(f"column {name} is not numeric: {error}") from error
    frame = pd.DataFrame(columns, index=batch.index.rename(INDEX))
    return frame.replace([np.inf, -np.inf], np.nan).sort_index(kind="stable")


def _split_duplicates(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    unique = frame[~frame.reset_index().duplicated().to_numpy()]
    contradicting = unique.index.duplicated(keep=False)
    return unique[~contradicting], unique[contradicting]


def _failures(
    frame: pd.DataFrame, timeline: pd.DataFrame, now: pd.Timestamp, config: ValidationConfig
) -> pd.DataFrame:
    index = pd.DatetimeIndex(frame.index)
    latest = now + pd.Timedelta(minutes=config.future_tolerance_minutes)
    phase_sum = frame[list(PHASE_POWERS)].sum(axis=1)
    checks = {
        FUTURE: index > latest,
        "implausibly_old_timestamp": index < pd.Timestamp(config.earliest_timestamp),
        "not_hour_aligned": index != index.floor(HOUR),
        "missing_value": frame[list(REQUIRED)].isna().any(axis=1),
        "phase_voltage_out_of_range": _outside(frame, PHASE_VOLTAGES, config.phase_voltage_v),
        "line_voltage_out_of_range": _outside(frame, LINE_VOLTAGES, config.line_voltage_v),
        "current_out_of_range": _outside(frame, PHASE_CURRENTS, config.current_a),
        "power_out_of_range": _outside(frame, (TARGET,), config.active_power_total_kw),
        "phase_sum_mismatch": (frame[TARGET] - phase_sum).abs() > config.phase_sum_tolerance_kw,
        "power_exceeds_apparent": _exceeds_apparent_power(frame, config.apparent_power_slack),
        "energy_counter_decreased": _judged(_energy_decreased(timeline), frame),
        "stuck_sensor": _judged(_stuck(timeline, config.stuck_run_hours), frame),
    }
    return pd.DataFrame(
        {name: np.asarray(failed, dtype=bool) for name, failed in checks.items()},
        index=frame.index,
    )


def _judged(rule: pd.Series, frame: pd.DataFrame) -> pd.Series:
    return rule.reindex(frame.index, fill_value=False)


def _outside(
    frame: pd.DataFrame, columns: tuple[str, ...], bounds: tuple[float, float]
) -> pd.Series:
    values = frame[list(columns)]
    return ((values < bounds[0]) | (values > bounds[1])).any(axis=1)


def _exceeds_apparent_power(frame: pd.DataFrame, slack: float) -> pd.Series:
    over = pd.Series(False, index=frame.index)
    for volts, amps, power in zip(PHASE_VOLTAGES, PHASE_CURRENTS, PHASE_POWERS, strict=True):
        over |= frame[power] > frame[volts] * frame[amps] / 1000 * slack
    return over


def _energy_decreased(timeline: pd.DataFrame) -> pd.Series:
    counter = timeline[ENERGY]
    decreased: pd.Series = counter < counter.ffill().shift(1)
    return decreased


def _stuck(timeline: pd.DataFrame, run_hours: int) -> pd.Series:
    power = timeline[TARGET]
    if power.empty:
        return power.astype(bool)
    first, last = power.index.min().floor(HOUR), power.index.max()
    grid = power.reindex(pd.date_range(first, last, freq=HOUR))
    run = (grid != grid.shift()).cumsum()
    long = grid.groupby(run).transform("size") >= run_hours
    stuck: pd.Series = long & grid.notna() & (grid != 0)
    return stuck


def _energy_rate_flags(
    accepted: pd.DataFrame, arrived: pd.Index, config: ValidationConfig
) -> pd.DataFrame:
    consecutive = accepted.index.to_series().diff() == HOUR
    used = accepted[ENERGY].diff()
    mean_power = (accepted[TARGET] + accepted[TARGET].shift()) / 2
    allowed = config.energy_rate_rel_tolerance * mean_power + config.energy_rate_abs_tolerance_kwh
    at = _where(consecutive & ((used - mean_power).abs() > allowed), arrived)
    detail = [
        f"counter rose {energy:.1f} kWh, mean power {power:.1f} kW"
        for energy, power in zip(used[at], mean_power[at], strict=True)
    ]
    return _flags(at, "energy_rate_mismatch", detail)


def _spike_flags(
    accepted: pd.DataFrame, arrived: pd.Index, config: ValidationConfig
) -> pd.DataFrame:
    power = accepted[TARGET]
    index = pd.DatetimeIndex(power.index)
    hour_of_week = [index.day_of_week, index.hour]
    groups = power.groupby(hour_of_week)
    distance = power - groups.transform("median")
    spread = distance.abs().groupby(hour_of_week).transform("median") * NORMAL_DEVIATIONS_PER_MAD
    score = distance / spread.where(spread > 0)
    enough = groups.transform("size") >= config.spike_min_samples
    at = _where(enough & (score.abs() > config.spike_robust_z), arrived)
    detail = [f"robust z {value:.1f} for this hour of the week" for value in score[at]]
    return _flags(at, "spike", detail)


def _where(rule: pd.Series, arrived: pd.Index) -> pd.Index:
    return rule.index[rule.to_numpy(dtype=bool) & rule.index.isin(arrived)]


def _flags(at: pd.Index, check: str, detail: list[str]) -> pd.DataFrame:
    return pd.DataFrame({INDEX: pd.DatetimeIndex(at), "check": check, "detail": detail})
