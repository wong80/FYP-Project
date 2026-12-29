#include "telemetry/measurement.h"

#include <cmath>
#include <limits>

namespace telemetry {

namespace {

template <typename Count>
std::optional<Count> countUnits(float value, double unitsPerWhole) {
  constexpr double largest = std::numeric_limits<Count>::max();
  const double units = std::round(static_cast<double>(value) * unitsPerWhole);
  const bool representable = units >= 0.0 && units <= largest;
  if (!representable) return std::nullopt;
  return static_cast<Count>(units);
}

}

std::optional<Measurement> measurementFrom(const RawMeasurement& raw) {
  const auto decivolts = countUnits<std::uint16_t>(raw.volts, 10.0);
  const auto milliamps = countUnits<std::uint32_t>(raw.amps, 1000.0);
  const auto deciwatts = countUnits<std::uint32_t>(raw.watts, 10.0);
  if (!decivolts || !milliamps || !deciwatts) return std::nullopt;
  return Measurement{*decivolts, *milliamps, *deciwatts};
}

}
