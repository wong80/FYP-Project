#include "telemetry/clock_registers.h"

#include <cstddef>

namespace telemetry {

namespace {

enum Position : std::size_t { second, minute, hour, weekday, day, month, year };

constexpr int century = 2000;
constexpr int notANumber = -1;
constexpr std::uint8_t withoutCenturyFlag = 0x7F;
constexpr std::int64_t secondsPerDay = 86400;
constexpr std::int64_t daysFromMondayToEpoch = 3;

std::uint8_t digitsOf(int number) {
  return static_cast<std::uint8_t>(number / 10 * 16 + number % 10);
}

int numberFrom(int digits) {
  const int tens = digits / 16;
  const int ones = digits % 16;
  return tens > 9 || ones > 9 ? notANumber : tens * 10 + ones;
}

int dayOfWeek(const CivilTime& time) {
  const CivilTime middayUtc{time.year, time.month, time.day, 20, 0, 0};
  const std::int64_t days = epochFromMalaysianTime(middayUtc) / secondsPerDay;
  return static_cast<int>((days + daysFromMondayToEpoch) % 7) + 1;
}

}

ClockRegisters registersFor(const CivilTime& time) {
  ClockRegisters registers{};
  registers[second] = digitsOf(time.second);
  registers[minute] = digitsOf(time.minute);
  registers[hour] = digitsOf(time.hour);
  registers[weekday] = digitsOf(dayOfWeek(time));
  registers[day] = digitsOf(time.day);
  registers[month] = digitsOf(time.month);
  registers[year] = digitsOf(time.year % 100);
  return registers;
}

CivilTime timeFrom(const ClockRegisters& registers) {
  return {century + numberFrom(registers[year]),
          numberFrom(registers[month] & withoutCenturyFlag),
          numberFrom(registers[day]),
          numberFrom(registers[hour]),
          numberFrom(registers[minute]),
          numberFrom(registers[second])};
}

}
