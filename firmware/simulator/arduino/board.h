#pragma once

#include <cstdint>
#include <deque>
#include <map>
#include <ostream>
#include <set>
#include <string>
#include <utility>
#include <vector>

namespace board {

struct MeterValues {
  float volts;
  float amps;
  float watts;
};

struct Board {
  std::uint64_t milliseconds = 0;
  std::map<std::pair<int, int>, MeterValues> meters;
  std::map<int, std::size_t> staleBytes;
  std::map<int, std::string> unfinishedLine;
  std::set<std::string> networks;
  std::set<int> i2cDevices;
  std::deque<char> typed;
  std::int64_t rtcLocalSeconds = 0;
  bool rtcLostPower = false;
  std::uint64_t rtcReadsFailFrom = ~0ULL;
  bool cardPresent = false;
  std::uint64_t watchdogFeeds = 0;
  std::size_t loopStack = 8192;
  std::string joinedNetwork;
  std::uint64_t joinedAt = 0;
  std::int64_t networkEpochAtBoot = 0;
  bool networkTimeStarted = false;
};

Board& state();
std::ostream& say();

}
