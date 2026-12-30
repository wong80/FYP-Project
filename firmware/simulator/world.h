#pragma once

#include <array>
#include <cstdint>
#include <filesystem>
#include <functional>
#include <map>
#include <optional>
#include <ostream>
#include <string>
#include <vector>

#include "json_line.h"
#include "script.h"
#include "telemetry/ports.h"

namespace simulator {

struct Reboot {
  std::string reason;
  milliseconds poweredOff{0};
};

struct EndOfScript {};

struct SimulatedMeter {
  telemetry::RawMeasurement values;
  bool silent = false;
  milliseconds hang{0};
};

struct SimulatedRtc {
  bool present = true;
  bool lostPower = false;
  bool garbled = false;
  std::int64_t fastBySeconds = 0;
  std::int64_t nextAnswerWrongBySeconds = 0;
};

struct SimulatedCard {
  bool present = true;
  bool mounted = false;
  bool full = false;
  std::optional<std::size_t> tearsAfter;
};

struct SimulatedNetwork {
  bool eduroam = true;
  bool eduroamLeadsNowhere = false;
  bool privateNetwork = true;
  bool internet = true;
  bool timeServer = true;
  std::optional<telemetry::WifiNetwork> joined;
  milliseconds joinedAt{0};
  milliseconds nextTimeSync{0};
};

struct SimulatedServer {
  std::optional<int> status;
  bool silent = false;
  bool refusesPassword = false;
  int repliesToLose = 0;
  milliseconds delay{250};
  int tokensIssued = 0;
  std::map<std::string, milliseconds> tokenExpiry;
  std::map<std::string, std::string> database;
};

inline constexpr char defaultDatabaseUrl[] = "https://example-meter.firebasedatabase.app";

struct DeviceSetup {
  std::size_t phases = 3;
  bool eduroamConfigured = true;
  bool privateNetworkConfigured = true;
  bool accountConfigured = true;
  std::string databaseUrl = defaultDatabaseUrl;
};

class World {
 public:
  World(std::vector<Step> steps, std::filesystem::path card, std::ostream& out);

  void boot(const Reboot& cause);
  void spend(milliseconds duration);
  void feedWatchdog(milliseconds timeout);

  milliseconds uptime() const;
  milliseconds now() const { return now_; }
  std::int64_t trueEpoch() const;
  bool connected() const;
  bool online() const;

  void report(const std::string& kind, const std::function<void(JsonLine&)>& describe);
  void reportCard();

  DeviceSetup setup;
  std::array<SimulatedMeter, 3> meters;
  SimulatedRtc rtc;
  SimulatedCard card;
  SimulatedNetwork network;
  SimulatedServer server;
  bool screenPresent = true;
  long long crystalPartsPerMillion = 0;
  std::int64_t pass = 0;
  const std::filesystem::path cardFolder;

 private:
  void moveTo(milliseconds time);
  void applyStepsUntil(milliseconds time);
  void apply(const std::vector<std::string>& words);

  std::vector<Step> steps_;
  std::size_t nextStep_ = 0;
  std::ostream& out_;
  std::int64_t startEpoch_;
  milliseconds now_{0};
  milliseconds bootedAt_{0};
  std::optional<milliseconds> watchdogDeadline_;
};

}
