#pragma once

#include "telemetry/ports.h"

class UptimeClock : public telemetry::SteadyClock {
 public:
  telemetry::Uptime now() override;
};
