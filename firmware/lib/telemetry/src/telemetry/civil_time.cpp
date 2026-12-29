#include "telemetry/civil_time.h"

namespace telemetry {

bool isValid(const CivilTime&) { return true; }

std::int64_t epochFromMalaysianTime(const CivilTime&) { return 0; }

CivilTime malaysianTime(std::int64_t) { return {1970, 1, 1, 8, 0, 0}; }

std::string timestamp(std::int64_t) { return ""; }

}
