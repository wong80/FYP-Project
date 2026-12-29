#pragma once

#include "telemetry/reading_format.h"

namespace telemetry {

class MinuteSchedule {
 public:
  bool isDue(const Moment& moment);
};

}
