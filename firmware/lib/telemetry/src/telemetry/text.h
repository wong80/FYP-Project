#pragma once

#include <cstddef>
#include <cstdint>
#include <string>

namespace telemetry {

std::string padded(std::uint64_t number, std::size_t digits);
std::string fixedPoint(std::uint32_t scaled, std::size_t decimals);

}
