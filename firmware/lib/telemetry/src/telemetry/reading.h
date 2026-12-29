#pragma once

#include <cstdint>

#include "telemetry/measurement.h"

namespace telemetry {

struct Reading {
  std::int64_t epoch;
  Phases phases;
};

}
