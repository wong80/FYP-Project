#include "telemetry/text.h"

namespace telemetry {

std::string padded(std::uint64_t number, std::size_t digits) {
  std::string text = std::to_string(number);
  if (text.size() < digits) text.insert(0, digits - text.size(), '0');
  return text;
}

std::string fixedPoint(std::uint32_t scaled, std::size_t decimals) {
  std::string text = padded(scaled, decimals + 1);
  text.insert(text.size() - decimals, 1, '.');
  return text;
}

}
