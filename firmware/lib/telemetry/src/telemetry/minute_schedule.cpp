#include "telemetry/minute_schedule.h"

namespace telemetry {

bool MinuteSchedule::isDue(const Moment&) { return true; }

}
