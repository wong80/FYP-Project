#pragma once

#include <cstdint>
#include <string>

#include "hardware.h"
#include "world.h"

namespace simulator {

class Device {
 public:
  explicit Device(World& world);

  void start(const std::string& resetReason);
  void pass();

 private:
  std::string signIn();

  World& world_;
  FakeRtc rtc_;
  FakeMeters meters_;
  FakeCard card_;
  FakeWifi wifi_;
  FakeHttp http_;
  FakeScreen screen_;
  std::string token_;
  int id_ = 0;
  int firebaseId_ = 0;
};

}
