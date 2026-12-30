INDEX = "dateTime"
TARGET = "activePowerT"
ENERGY = "importActiveEnergyT"
PHASES = ("A", "B", "C")
PHASE_VOLTAGES = tuple(f"voltage{phase}" for phase in PHASES)
PHASE_CURRENTS = tuple(f"current{phase}" for phase in PHASES)
PHASE_POWERS = tuple(f"activePower{phase}" for phase in PHASES)
LINE_VOLTAGES = ("voltageL12", "voltageL23", "voltageL31")
REQUIRED = (*PHASE_VOLTAGES, *PHASE_CURRENTS, *PHASE_POWERS, TARGET)
READING_COLUMNS = (
    ENERGY,
    *PHASE_CURRENTS,
    *PHASE_VOLTAGES,
    TARGET,
    *PHASE_POWERS,
    *LINE_VOLTAGES,
)
