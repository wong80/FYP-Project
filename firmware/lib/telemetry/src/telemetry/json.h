#pragma once

#include <optional>
#include <string>
#include <string_view>

namespace telemetry {

std::string jsonText(std::string_view text);
std::optional<std::string> findJsonText(std::string_view json, std::string_view name);

}
