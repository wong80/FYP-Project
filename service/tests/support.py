import numpy as np
import pandas as pd

from chiller_forecast.domain.columns import INDEX, READING_COLUMNS

MONDAY = "2024-03-04"


def make_readings(
    hours: int = 24 * 21, start: str = MONDAY, seed: int = 0, weather_kw: float = 0
) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    index = pd.date_range(start, periods=hours, freq="h", name=INDEX)
    working = ((index.hour >= 9) & (index.hour <= 22)).astype(float)
    weekend = np.where(index.day_of_week >= 5, 0.5, 1.0)
    total = 20 + 300 * working * weekend + rng.normal(0, 15, hours).clip(-15, 15)
    total += weather_kw * slow_drift(hours, seed)
    frame = pd.DataFrame(index=index)
    for phase, share in zip("ABC", (0.3, 0.37, 0.33), strict=True):
        power = total * share
        frame[f"voltage{phase}"] = 240 + rng.normal(0, 3, hours)
        frame[f"activePower{phase}"] = power
        frame[f"current{phase}"] = power * 1000 / frame[f"voltage{phase}"] / 0.9
    frame["activePowerT"] = frame[["activePowerA", "activePowerB", "activePowerC"]].sum(axis=1)
    frame["importActiveEnergyT"] = 2_600_000 + frame["activePowerT"].cumsum()
    for column in ("voltageL12", "voltageL23", "voltageL31"):
        frame[column] = 415 + rng.normal(0, 3, hours)
    return frame[list(READING_COLUMNS)]


def slow_drift(hours: int, seed: int) -> np.ndarray:
    steps = np.random.default_rng(seed + 1).normal(0, 0.25, hours)
    level, drift = 0.0, np.empty(hours)
    for hour, step in enumerate(steps):
        level = min(max(0.97 * level + step, -2), 2)
        drift[hour] = level + 2
    return drift


def with_power(frame: pd.DataFrame, rows: pd.Index, kilowatts: float) -> pd.DataFrame:
    changed = frame.copy()
    for phase in "ABC":
        changed.loc[rows, f"activePower{phase}"] = kilowatts / 3
        volts = changed.loc[rows, f"voltage{phase}"]
        changed.loc[rows, f"current{phase}"] = kilowatts / 3 * 1000 / volts / 0.9
    changed.loc[rows, "activePowerT"] = kilowatts
    return changed
