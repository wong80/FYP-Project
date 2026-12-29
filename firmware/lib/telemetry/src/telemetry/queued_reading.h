#pragma once

#include "telemetry/reading.h"

namespace telemetry {

class QueuedReading {
 public:
  QueuedReading() = default;
  explicit QueuedReading(const Reading& reading) : reading_(reading) {}

  Reading reading() const { return reading_; }

 private:
  Reading reading_{};
};

}
