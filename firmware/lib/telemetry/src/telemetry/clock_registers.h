#pragma once

#include <array>
#include <cstdint>

#include "telemetry/civil_time.h"

namespace telemetry {

using ClockRegisters = std::array<std::uint8_t, 7>;

ClockRegisters registersFor(const CivilTime& time);
CivilTime timeFrom(const ClockRegisters& registers);

}
