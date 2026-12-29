import math
from collections.abc import Sequence
from dataclasses import dataclass

from chiller_forecast.config import GateConfig
from chiller_forecast.domain.evaluation import Metrics


@dataclass(frozen=True)
class Gate:
    id: str
    passed: bool
    detail: str


def judge(
    challenger: Metrics, champion: Metrics | None, historical_max: float, limits: GateConfig
) -> list[Gate]:
    gates = [] if champion is None else _against_champion(challenger, champion, limits)
    naive_limit = limits.max_vs_naive * challenger.naive_mae
    power_limit = limits.max_pred_vs_hist_max * historical_max
    gates += [
        Gate(
            "G2",
            challenger.mae_where_naive <= naive_limit,
            f"MAE {challenger.mae_where_naive:.2f} kW, limit {naive_limit:.2f} kW "
            f"({limits.max_vs_naive:.0%} of same hour last week)",
        ),
        Gate(
            "G3",
            challenger.r2 >= limits.min_r2,
            f"R2 {challenger.r2:.3f}, floor {limits.min_r2}",
        ),
        Gate(
            "G5",
            abs(challenger.bias) <= limits.max_abs_bias_kw,
            f"bias {challenger.bias:+.2f} kW, limit {limits.max_abs_bias_kw} kW either way",
        ),
        Gate(
            "G6",
            challenger.lowest >= 0 and challenger.highest <= power_limit,
            f"forecasts {challenger.lowest:.1f} to {challenger.highest:.1f} kW, "
            f"limit 0 to {power_limit:.1f} kW",
        ),
    ]
    return sorted(gates, key=lambda gate: gate.id)


def passed(gates: Sequence[Gate]) -> bool:
    return bool(gates) and all(gate.passed for gate in gates)


def _against_champion(challenger: Metrics, champion: Metrics, limits: GateConfig) -> list[Gate]:
    target = champion.mae * (1 - limits.min_improvement)
    worse = [
        name
        for name, error in challenger.segments.items()
        if not math.isnan(champion.segments[name])
        and not error <= limits.max_segment_regression * champion.segments[name]
    ]
    return [
        Gate(
            "G1",
            challenger.mae <= target,
            f"MAE {challenger.mae:.2f} kW, champion {champion.mae:.2f} kW, needs {target:.2f} kW",
        ),
        Gate(
            "G4",
            not worse,
            f"worse than the champion on {', '.join(worse)}" if worse else "no segment got worse",
        ),
    ]
