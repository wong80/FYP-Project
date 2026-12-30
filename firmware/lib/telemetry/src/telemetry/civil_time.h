#pragma once

#include <cstdint>
#include <string>

namespace telemetry {

struct CivilTime {
  int year;
  int month;
  int day;
  int hour;
  int minute;
  int second;
};

bool isValid(const CivilTime& time);
std::int64_t epochFromMalaysianTime(const CivilTime& time);
CivilTime malaysianTime(std::int64_t epoch);
std::string timestamp(std::int64_t epoch);

}
