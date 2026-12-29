#include "telemetry/clock_registers.h"

namespace telemetry {

ClockRegisters registersFor(const CivilTime&) { return {}; }

CivilTime timeFrom(const ClockRegisters&) { return {}; }

}
