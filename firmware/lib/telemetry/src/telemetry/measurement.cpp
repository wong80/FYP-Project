#include "telemetry/measurement.h"

#include <cmath>
#include <limits>

namespace telemetry {

namespace {

std::optional<std::uint32_t> countUnits(float value, double unitsPerWhole) {
  constexpr double largest = std::numeric_limits<std::uint32_t>::max();
  const double units = std::round(static_cast<double>(value) * unitsPerWhole);
  const bool representable = units >= 0.0 && units <= largest;
  if (!representable) return std::nullopt;
  return static_cast<std::uint32_t>(units);
}

}

std::optional<Measurement> measurementFrom(const RawMeasurement& raw) {
  const auto decivolts = countUnits(raw.volts, 10.0);
  const auto milliamps = countUnits(raw.amps, 1000.0);
  const auto deciwatts = countUnits(raw.watts, 10.0);
  if (!decivolts || !milliamps || !deciwatts) return std::nullopt;
  return Measurement{*decivolts, *milliamps, *deciwatts};
}

}
