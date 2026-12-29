#include "telemetry/civil_time.h"

#include "telemetry/text.h"

namespace telemetry {

namespace {

constexpr std::int64_t malaysianOffset = 8 * 3600;
constexpr std::int64_t secondsPerDay = 86400;
constexpr std::int64_t daysPerEra = 146097;
constexpr std::int64_t daysFromEraZeroToEpoch = 719468;

constexpr std::int64_t floorDivide(std::int64_t value, std::int64_t divisor) {
  return value >= 0 ? value / divisor : -((-value + divisor - 1) / divisor);
}

constexpr bool isLeapYear(int year) {
  return year % 4 == 0 && (year % 100 != 0 || year % 400 == 0);
}

int daysInMonth(int year, int month) {
  if (month == 2) return isLeapYear(year) ? 29 : 28;
  return month == 4 || month == 6 || month == 9 || month == 11 ? 30 : 31;
}

std::int64_t daysSinceEpoch(int year, int month, int day) {
  const std::int64_t marchYear = month <= 2 ? year - 1 : year;
  const std::int64_t era = floorDivide(marchYear, 400);
  const std::int64_t yearOfEra = marchYear - era * 400;
  const std::int64_t monthFromMarch = (month + 9) % 12;
  const std::int64_t dayOfYear = (153 * monthFromMarch + 2) / 5 + day - 1;
  const std::int64_t dayOfEra = yearOfEra * 365 + yearOfEra / 4 - yearOfEra / 100 + dayOfYear;
  return era * daysPerEra + dayOfEra - daysFromEraZeroToEpoch;
}

}

bool isValid(const CivilTime& time) {
  return time.month >= 1 && time.month <= 12 && time.day >= 1 &&
         time.day <= daysInMonth(time.year, time.month) && time.hour >= 0 && time.hour <= 23 &&
         time.minute >= 0 && time.minute <= 59 && time.second >= 0 && time.second <= 59;
}

std::int64_t epochFromMalaysianTime(const CivilTime& time) {
  return daysSinceEpoch(time.year, time.month, time.day) * secondsPerDay + time.hour * 3600 +
         time.minute * 60 + time.second - malaysianOffset;
}

CivilTime malaysianTime(std::int64_t epoch) {
  const std::int64_t local = epoch + malaysianOffset;
  const std::int64_t days = floorDivide(local, secondsPerDay);
  const int secondOfDay = static_cast<int>(local - days * secondsPerDay);
  const std::int64_t shifted = days + daysFromEraZeroToEpoch;
  const std::int64_t era = floorDivide(shifted, daysPerEra);
  const std::int64_t dayOfEra = shifted - era * daysPerEra;
  const std::int64_t yearOfEra =
      (dayOfEra - dayOfEra / 1460 + dayOfEra / 36524 - dayOfEra / 146096) / 365;
  const std::int64_t dayOfYear = dayOfEra - (365 * yearOfEra + yearOfEra / 4 - yearOfEra / 100);
  const std::int64_t monthFromMarch = (5 * dayOfYear + 2) / 153;
  const int day = static_cast<int>(dayOfYear - (153 * monthFromMarch + 2) / 5 + 1);
  const int month = static_cast<int>(monthFromMarch < 10 ? monthFromMarch + 3 : monthFromMarch - 9);
  const int year = static_cast<int>(yearOfEra + era * 400 + (month <= 2 ? 1 : 0));
  return {year, month, day, secondOfDay / 3600, secondOfDay / 60 % 60, secondOfDay % 60};
}

std::string timestamp(std::int64_t epoch) {
  const CivilTime time = malaysianTime(epoch);
  const auto digits = [](int number, std::size_t count) {
    return padded(static_cast<std::uint64_t>(number), count);
  };
  return digits(time.year, 4) + '-' + digits(time.month, 2) + '-' + digits(time.day, 2) + 'T' +
         digits(time.hour, 2) + ':' + digits(time.minute, 2) + ':' + digits(time.second, 2) +
         "+08:00";
}

}
