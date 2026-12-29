#pragma once

#include <cstddef>
#include <optional>

#include "telemetry/measurement.h"
#include "telemetry/ports.h"
#include "telemetry/reading_format.h"

namespace telemetry {

struct DeviceStatus {
  std::size_t phaseCount;
  Phases phases;
  std::optional<std::int64_t> epoch;
  std::optional<WifiNetwork> network;
  bool cardWorks;
  std::optional<std::size_t> waitingReadings;
};

ScreenPage statusPage(const DeviceStatus& status);

}
