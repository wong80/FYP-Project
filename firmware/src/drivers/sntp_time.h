#pragma once

#include <cstdint>
#include <optional>

#include "telemetry/ports.h"

class SntpTime : public telemetry::NetworkTime {
 public:
  SntpTime();

  std::optional<std::int64_t> takeSyncedEpoch() override;
};
