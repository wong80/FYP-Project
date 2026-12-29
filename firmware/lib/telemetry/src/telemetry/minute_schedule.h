#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

#include "telemetry/reading_format.h"

namespace telemetry {

class MinuteSchedule {
 public:
  bool isDue(const Moment& moment);

 private:
  static constexpr std::size_t minutesPerDay = 1440;

  bool claim(std::uint32_t minute);

  std::array<std::uint32_t, minutesPerDay> claimed_{};
  std::int64_t uptimeMinute_ = 0;
  bool clockWasKnown_ = false;
};

}
