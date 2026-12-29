#include "telemetry/json.h"

namespace telemetry {

std::string jsonText(std::string_view text) { return std::string(text); }

std::optional<std::string> findJsonText(std::string_view, std::string_view) { return std::nullopt; }

}
