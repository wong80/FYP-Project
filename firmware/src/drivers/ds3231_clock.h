#pragma once

#include <optional>

#include "telemetry/ports.h"

class Ds3231Clock : public telemetry::RealTimeClock {
 public:
  std::optional<telemetry::RtcReading> read() override;
  bool write(const telemetry::CivilTime& malaysianTime) override;
};
