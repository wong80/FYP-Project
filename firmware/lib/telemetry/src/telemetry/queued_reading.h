#pragma once

#include <array>
#include <cstdint>

#include "telemetry/reading.h"

namespace telemetry {

class QueuedReading {
 public:
  QueuedReading() = default;
  explicit QueuedReading(const Reading& reading);

  Reading reading() const;

 private:
  std::uint32_t epoch_ = 0;
  std::array<std::uint32_t, maxPhases> milliamps_{};
  std::array<std::uint32_t, maxPhases> deciwatts_{};
  std::array<std::uint16_t, maxPhases> decivolts_{};
  std::uint16_t answeredBits_ = 0;
};

}
