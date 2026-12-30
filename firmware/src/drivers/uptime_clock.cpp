#include "drivers/uptime_clock.h"

#include <esp_timer.h>

telemetry::Uptime UptimeClock::now() {
  return std::chrono::duration_cast<telemetry::Uptime>(
      std::chrono::microseconds(esp_timer_get_time()));
}
