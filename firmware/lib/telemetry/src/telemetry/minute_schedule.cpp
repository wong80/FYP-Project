#include "telemetry/minute_schedule.h"

#include <utility>

namespace telemetry {

bool MinuteSchedule::isDue(const Moment& moment) {
  const std::int64_t uptimeMinute = moment.uptime.count() / 60;
  const bool uptimeMinuteStarted = std::exchange(uptimeMinute_, uptimeMinute) != uptimeMinute;
  if (!moment.epoch) return uptimeMinuteStarted;
  const bool unclaimed = claim(static_cast<std::uint32_t>(*moment.epoch / 60));
  const bool isFirstKnownMinute = !std::exchange(clockWasKnown_, true);
  return unclaimed && !isFirstKnownMinute;
}

bool MinuteSchedule::claim(std::uint32_t minute) {
  return std::exchange(claimed_[minute % minutesPerDay], minute) != minute;
}

}
