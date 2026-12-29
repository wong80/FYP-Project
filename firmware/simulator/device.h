#pragma once

#include <string>

#include "hardware.h"
#include "telemetry/recorder.h"
#include "world.h"

namespace simulator {

class Device {
 public:
  explicit Device(World& world);

  void start(const std::string& resetReason) { recorder_.start(resetReason); }
  void pass() { recorder_.pass(); }

 private:
  FakeSteadyClock clock_;
  FakeRtc rtc_;
  FakeNetworkTime networkTime_;
  FakeMeters meters_;
  FakeCard card_;
  FakeWifi wifi_;
  FakeHttp http_;
  FakeScreen screen_;
  FakeWatchdog watchdog_;
  FakeConsole console_;
  telemetry::Recorder recorder_;
};

}
