#include "drivers/loop_watchdog.h"

#include <esp_task_wdt.h>

#include <cstdint>

namespace {

constexpr std::uint32_t secondsUntilRestart = 120;

}

LoopWatchdog::LoopWatchdog() {
  esp_task_wdt_init(secondsUntilRestart, true);
  esp_task_wdt_add(nullptr);
}

void LoopWatchdog::feed() { esp_task_wdt_reset(); }
