#pragma once

#include <cstddef>
#include <optional>
#include <string_view>
#include <vector>

#include "telemetry/notice.h"
#include "telemetry/ports.h"

namespace telemetry {

std::string_view nameOf(WifiNetwork network);

class NetworkSupervisor {
 public:
  NetworkSupervisor(WifiRadio& radio, std::vector<WifiNetwork> networks);

  void update(Uptime now, Notices& notices);
  void tryNextNetwork(Uptime now, Notices& notices);
  std::optional<WifiNetwork> current() const;

 private:
  enum class State { pausing, joining, connected };

  void join(std::size_t index, Uptime now);
  void joinAfter(std::size_t index, Uptime now);

  WifiRadio& radio_;
  std::vector<WifiNetwork> networks_;
  State state_ = State::pausing;
  std::size_t index_ = 0;
  Uptime deadline_{0};
};

}
