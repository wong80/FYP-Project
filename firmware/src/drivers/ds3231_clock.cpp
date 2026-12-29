#include "drivers/ds3231_clock.h"

#include <Wire.h>

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>

#include "telemetry/clock_registers.h"

namespace {

constexpr std::uint8_t chipAddress = 0x68;
constexpr std::uint8_t timePosition = 0x00;
constexpr std::uint8_t statusPosition = 0x0F;
constexpr std::uint8_t lostPowerFlag = 0x80;

using Content = std::array<std::uint8_t, statusPosition + 1>;

bool send(std::uint8_t position, const std::uint8_t* bytes, std::size_t size) {
  Wire.beginTransmission(chipAddress);
  Wire.write(position);
  Wire.write(bytes, size);
  return Wire.endTransmission() == 0;
}

std::optional<Content> receive() {
  Content content{};
  constexpr auto size = static_cast<std::uint8_t>(content.size());
  if (!send(timePosition, nullptr, 0)) return std::nullopt;
  if (Wire.requestFrom(chipAddress, size) != size) return std::nullopt;
  for (auto& byte : content) byte = static_cast<std::uint8_t>(Wire.read());
  return content;
}

}

std::optional<telemetry::RtcReading> Ds3231Clock::read() {
  const auto content = receive();
  if (!content) return std::nullopt;
  telemetry::ClockRegisters time{};
  std::copy_n(content->begin(), time.size(), time.begin());
  const bool lostPower = (content->at(statusPosition) & lostPowerFlag) != 0;
  return telemetry::RtcReading{telemetry::timeFrom(time), lostPower};
}

bool Ds3231Clock::write(const telemetry::CivilTime& malaysianTime) {
  const auto content = receive();
  if (!content) return false;
  const auto time = telemetry::registersFor(malaysianTime);
  const auto status = static_cast<std::uint8_t>(content->at(statusPosition) & ~lostPowerFlag);
  return send(timePosition, time.data(), time.size()) && send(statusPosition, &status, 1);
}
