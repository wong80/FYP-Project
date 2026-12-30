#pragma once

#include <cstdint>
#include <optional>
#include <string_view>

#include "telemetry/notice.h"
#include "telemetry/ports.h"

namespace telemetry {

class Timekeeper {
 public:
  Timekeeper(RealTimeClock& rtc, NetworkTime& network) : rtc_(rtc), network_(network) {}

  void update(Uptime now, Notices& notices);
  std::optional<std::int64_t> epochAt(Uptime now) const;

 private:
  struct Anchor {
    std::int64_t epoch;
    Uptime at;
  };

  void compareWithRtc(Uptime now, Notices& notices);
  std::optional<RtcReading> readRtcTwice();
  void adopt(std::int64_t epoch, Uptime now, std::string_view source, Notices& notices);
  bool agreesWith(std::int64_t epoch, Uptime now) const;

  RealTimeClock& rtc_;
  NetworkTime& network_;
  std::optional<Anchor> anchor_;
  std::optional<Uptime> lastNetworkTime_;
  Uptime nextRtcCheck_{0};
  bool reportedNotSet_ = false;
};

}
