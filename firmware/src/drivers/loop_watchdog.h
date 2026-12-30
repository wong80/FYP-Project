#pragma once

#include "telemetry/ports.h"

class LoopWatchdog : public telemetry::Watchdog {
 public:
  LoopWatchdog();

  void feed() override;
};
