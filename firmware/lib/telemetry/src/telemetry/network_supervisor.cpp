#include "telemetry/network_supervisor.h"

#include <string>
#include <utility>

namespace telemetry {

namespace {

using namespace std::chrono_literals;

constexpr Uptime timeToJoin = 30s;
constexpr Uptime pauseAfterAllFailed = 60s;

}

std::string_view nameOf(WifiNetwork network) {
  return network == WifiNetwork::eduroam ? "eduroam" : "private";
}

NetworkSupervisor::NetworkSupervisor(WifiRadio& radio, std::vector<WifiNetwork> networks)
    : radio_(radio), networks_(std::move(networks)) {}

void NetworkSupervisor::update(Uptime now, Notices& notices) {
  if (networks_.empty()) return;
  const bool connected = radio_.connected();
  switch (state_) {
    case State::connected:
      if (connected) return;
      notices.push_back({"network_down", std::string(nameOf(networks_[index_]))});
      join(0, now);
      return;
    case State::joining:
      if (connected) {
        state_ = State::connected;
        notices.push_back({"network_up", std::string(nameOf(networks_[index_]))});
      } else if (now >= deadline_) {
        joinAfter(index_, now);
      }
      return;
    case State::pausing:
      if (now >= deadline_) join(0, now);
      return;
  }
}

void NetworkSupervisor::tryNextNetwork(Uptime now, Notices& notices) {
  if (state_ != State::connected) return;
  notices.push_back({"network_down", std::string(nameOf(networks_[index_]))});
  joinAfter(index_, now);
}

std::optional<WifiNetwork> NetworkSupervisor::current() const {
  if (state_ != State::connected) return std::nullopt;
  return networks_[index_];
}

void NetworkSupervisor::join(std::size_t index, Uptime now) {
  index_ = index;
  state_ = State::joining;
  deadline_ = now + timeToJoin;
  radio_.join(networks_[index]);
}

void NetworkSupervisor::joinAfter(std::size_t index, Uptime now) {
  radio_.leave();
  if (index + 1 < networks_.size()) {
    join(index + 1, now);
  } else {
    state_ = State::pausing;
    deadline_ = now + pauseAfterAllFailed;
  }
}

}
