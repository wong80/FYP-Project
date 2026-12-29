#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>

#include "telemetry/ports.h"

namespace telemetry {

inline constexpr std::size_t maxPhases = 3;

struct Measurement {
  std::uint32_t decivolts;
  std::uint32_t milliamps;
  std::uint32_t deciwatts;
};

using Phases = std::array<std::optional<Measurement>, maxPhases>;

std::optional<Measurement> measurementFrom(const RawMeasurement& raw);

}
