#include "telemetry/timekeeper.h"

#include <string>
#include <utility>

#include "telemetry/civil_time.h"

namespace telemetry {

namespace {

using namespace std::chrono_literals;

constexpr Uptime networkTimeStaysBetterFor = 2h;
constexpr Uptime timeBetweenRtcChecks = 1h;
constexpr Uptime timeBetweenRtcSearches = 60s;
constexpr std::int64_t toleratedSeconds = 1;
constexpr int firstPlausibleYear = 2025;
constexpr int lastPlausibleYear = 2099;

std::optional<std::int64_t> trustedEpoch(const std::optional<RtcReading>& reading) {
  if (!reading || reading->lostPower || !isValid(reading->malaysianTime)) return std::nullopt;
  const int year = reading->malaysianTime.year;
  if (year < firstPlausibleYear || year > lastPlausibleYear) return std::nullopt;
  return epochFromMalaysianTime(reading->malaysianTime);
}

bool isClose(std::int64_t one, std::int64_t other) {
  return one - other <= toleratedSeconds && other - one <= toleratedSeconds;
}

std::string signedSeconds(std::int64_t seconds) {
  return (seconds > 0 ? "+" : "") + std::to_string(seconds) + " s";
}

}

void Timekeeper::update(Uptime now, Notices& notices) {
  if (const auto epoch = network_.takeSyncedEpoch()) {
    lastNetworkTime_ = now;
    adopt(*epoch, now, "ntp", notices);
    nextRtcCheck_ = now;
  }
  if (now >= nextRtcCheck_) compareWithRtc(now, notices);
}

std::optional<std::int64_t> Timekeeper::epochAt(Uptime now) const {
  if (!anchor_) return std::nullopt;
  return anchor_->epoch +
         std::chrono::duration_cast<std::chrono::seconds>(now - anchor_->at).count();
}

void Timekeeper::compareWithRtc(Uptime now, Notices& notices) {
  const auto reading = readRtcTwice();
  const auto epoch = trustedEpoch(reading);
  const bool networkTimeIsFresh =
      lastNetworkTime_ && now - *lastNetworkTime_ < networkTimeStaysBetterFor;
  if (epoch && !networkTimeIsFresh) adopt(*epoch, now, "rtc", notices);
  if (!anchor_ && !std::exchange(reportedNotSet_, true)) {
    notices.push_back({"clock_not_set", reading ? "rtc lost power" : "rtc missing"});
  }
  const bool rtcIsRight = epoch && agreesWith(*epoch, now);
  const bool rtcWasSet =
      reading && anchor_ && !rtcIsRight && rtc_.write(malaysianTime(*epochAt(now)));
  nextRtcCheck_ = now + (rtcIsRight || rtcWasSet ? timeBetweenRtcChecks : timeBetweenRtcSearches);
}

std::optional<RtcReading> Timekeeper::readRtcTwice() {
  const auto first = rtc_.read();
  const auto second = rtc_.read();
  const auto before = trustedEpoch(first);
  const auto after = trustedEpoch(second);
  const bool isConfirmed = before == after || (before && after && isClose(*before, *after));
  return isConfirmed ? second : std::nullopt;
}

void Timekeeper::adopt(std::int64_t epoch, Uptime now, std::string_view source, Notices& notices) {
  if (agreesWith(epoch, now)) return;
  const auto before = epochAt(now);
  anchor_ = Anchor{epoch, now};
  if (before) {
    notices.push_back({"clock_corrected", signedSeconds(epoch - *before)});
  } else {
    notices.push_back({"clock_set", std::string(source)});
  }
}

bool Timekeeper::agreesWith(std::int64_t epoch, Uptime now) const {
  const auto current = epochAt(now);
  return current && isClose(epoch, *current);
}

}
