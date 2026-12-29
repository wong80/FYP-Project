#include "hardware.h"

#include <cmath>
#include <limits>
#include <utility>

#include "firebase.h"

namespace simulator {

namespace {

constexpr milliseconds associationTime{3'000};
constexpr milliseconds firstTimeSyncDelay{2'000};
constexpr milliseconds timeSyncInterval{10'800'000};
constexpr milliseconds meterReplyTime{60};
constexpr milliseconds meterTimeout{100};
constexpr milliseconds nameLookupTimeout{15'000};
constexpr milliseconds slowestFailure{36'000};
constexpr milliseconds replyTimeout{5'000};
constexpr int noReply = -1;

}

std::optional<telemetry::RtcReading> FakeRtc::read() {
  if (!world_.rtc.present) return std::nullopt;
  if (world_.rtc.garbled) return telemetry::RtcReading{{2165, 165, 165, 165, 165, 85}, false};
  const std::int64_t wrongBy = std::exchange(world_.rtc.nextAnswerWrongBySeconds, 0);
  const std::int64_t shown = world_.trueEpoch() + world_.rtc.fastBySeconds + wrongBy;
  return telemetry::RtcReading{telemetry::malaysianTime(shown), world_.rtc.lostPower};
}

bool FakeRtc::write(const telemetry::CivilTime& malaysianTime) {
  if (!world_.rtc.present) return false;
  const std::int64_t epoch = telemetry::epochFromMalaysianTime(malaysianTime);
  world_.rtc.fastBySeconds = epoch - world_.trueEpoch();
  world_.rtc.lostPower = false;
  world_.report("rtc_set", [&](JsonLine& line) { line.text("time", telemetry::timestamp(epoch)); });
  return true;
}

std::optional<std::int64_t> FakeNetworkTime::takeSyncedEpoch() {
  SimulatedNetwork& network = world_.network;
  const bool reachable = world_.online() && network.timeServer;
  if (!reachable || world_.now() < network.nextTimeSync) return std::nullopt;
  network.nextTimeSync = world_.now() + timeSyncInterval;
  return world_.trueEpoch();
}

telemetry::RawMeasurement FakeMeters::read(std::size_t index) {
  if (index == 0) world_.report("measured", [](JsonLine&) {});
  SimulatedMeter& meter = world_.meters.at(index);
  world_.spend(std::exchange(meter.hang, milliseconds{0}));
  world_.spend(meter.silent ? meterTimeout : meterReplyTime);
  if (!meter.silent) return meter.values;
  const float nothing = std::numeric_limits<float>::quiet_NaN();
  return {nothing, meter.values.amps, meter.values.watts};
}

bool FakeCard::mount() {
  world_.card.mounted = world_.card.present;
  if (world_.card.mounted) std::filesystem::create_directories(world_.cardFolder);
  return world_.card.mounted;
}

std::optional<telemetry::FileEnd> FakeCard::end(const std::string& path) {
  if (!world_.card.mounted) return std::nullopt;
  return telemetry::StdioLogStore::end(path);
}

bool FakeCard::append(const std::string& path, std::string_view text) {
  if (!world_.card.mounted || world_.card.full) return false;
  if (const auto kept = std::exchange(world_.card.tearsAfter, std::nullopt)) {
    telemetry::StdioLogStore::append(path, text.substr(0, *kept));
    throw Reboot{"brownout"};
  }
  return telemetry::StdioLogStore::append(path, text);
}

void FakeWifi::join(telemetry::WifiNetwork network) {
  world_.network.joined = network;
  world_.network.joinedAt = world_.now() + associationTime;
  world_.network.nextTimeSync = world_.network.joinedAt + firstTimeSyncDelay;
  world_.report("join", [&](JsonLine& line) {
    line.text("network", network == telemetry::WifiNetwork::eduroam ? "eduroam" : "private");
  });
}

telemetry::HttpResponse FakeHttp::send(const telemetry::HttpRequest& request) {
  const milliseconds started = world_.now();
  const telemetry::HttpResponse response = exchange(request);
  world_.report("request", [&](JsonLine& line) {
    line.text("method", request.method)
        .text("url", request.url)
        .text("body", request.body)
        .number("status", response.status)
        .number("pass", world_.pass)
        .number("took_ms", (world_.now() - started).count());
  });
  return response;
}

telemetry::HttpResponse FakeHttp::exchange(const telemetry::HttpRequest& request) {
  if (!world_.connected()) return {noReply, ""};
  if (!world_.online()) {
    world_.spend(nameLookupTimeout);
    return {noReply, ""};
  }
  if (world_.server.silent) {
    world_.spend(slowestFailure);
    return {noReply, ""};
  }
  world_.spend(world_.server.delay);
  if (!world_.connected()) return {noReply, ""};
  const telemetry::HttpResponse response = answerAsFirebase(world_, request);
  if (request.method == "PUT" && world_.server.repliesToLose > 0) {
    --world_.server.repliesToLose;
    world_.spend(replyTimeout);
    return {noReply, ""};
  }
  return response;
}

bool FakeScreen::show(const telemetry::ScreenPage& page) {
  if (!world_.screenPresent) return false;
  world_.report("screen", [&](JsonLine& line) {
    line.texts("large", {page.large.begin(), page.large.end()})
        .texts("small", {page.small.begin(), page.small.end()});
  });
  return true;
}

}
