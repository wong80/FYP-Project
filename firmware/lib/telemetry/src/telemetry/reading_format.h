#pragma once

#include <chrono>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>

#include "telemetry/measurement.h"

namespace telemetry {

struct Moment {
  std::optional<std::int64_t> epoch;
  std::chrono::seconds uptime;
};

inline constexpr std::string_view readingsHeader =
    "epoch,timestamp,uptime_s,voltage1,current1,power1,voltage2,current2,power2,"
    "voltage3,current3,power3";
inline constexpr std::string_view eventsHeader = "epoch,timestamp,uptime_s,event,detail";

std::string volts(const Measurement& measurement);
std::string amps(const Measurement& measurement);
std::string watts(const Measurement& measurement);
std::string readingRow(const Moment& moment, const Phases& phases);
std::string readingJson(std::int64_t epoch, const Phases& phases);
std::string eventRow(const Moment& moment, std::string_view event, std::string_view detail);

}
