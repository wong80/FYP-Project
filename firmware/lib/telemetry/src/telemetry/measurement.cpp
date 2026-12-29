#include "telemetry/measurement.h"

namespace telemetry {

std::optional<Measurement> measurementFrom(const RawMeasurement&) { return Measurement{0, 0, 0}; }

}
