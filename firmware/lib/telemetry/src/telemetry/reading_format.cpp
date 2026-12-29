#include "telemetry/reading_format.h"

namespace telemetry {

std::string readingRow(const Moment&, const Phases&) { return ""; }

std::string readingJson(std::int64_t, const Phases&) { return "{}"; }

std::string eventRow(const Moment&, std::string_view, std::string_view) { return ""; }

}
