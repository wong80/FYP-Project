#include "drivers/sntp_time.h"

#include <Arduino.h>
#include <esp_sntp.h>
#include <esp_timer.h>
#include <sys/time.h>

#include <atomic>

namespace {

constexpr std::int64_t nothingNew = 0;

std::atomic<std::int64_t> epochMillisecondsAtBoot{nothingNew};

std::int64_t uptimeMilliseconds() { return esp_timer_get_time() / 1000; }

void rememberTime(timeval* time) {
  const std::int64_t epochMilliseconds = std::int64_t{time->tv_sec} * 1000 + time->tv_usec / 1000;
  epochMillisecondsAtBoot = epochMilliseconds - uptimeMilliseconds();
}

}

SntpTime::SntpTime() {
  sntp_set_time_sync_notification_cb(rememberTime);
  configTime(0, 0, "pool.ntp.org", "time.google.com", "time.cloudflare.com");
}

std::optional<std::int64_t> SntpTime::takeSyncedEpoch() {
  const std::int64_t atBoot = epochMillisecondsAtBoot.exchange(nothingNew);
  if (atBoot == nothingNew) return std::nullopt;
  return (atBoot + uptimeMilliseconds()) / 1000;
}
