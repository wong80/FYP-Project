#pragma once

#include <Arduino.h>
#include <PZEM004Tv30.h>

#include <cstddef>
#include <vector>

#include "pins.h"
#include "telemetry/ports.h"

struct MeterPort {
  HardwareSerial& port;
  pins::UartPins wiring;
};

class PzemMeters : public telemetry::Meters {
 public:
  explicit PzemMeters(const std::vector<MeterPort>& ports);

  std::size_t count() const override { return meters_.size(); }
  bool occupyConsolePort() const override { return occupyConsolePort_; }
  telemetry::RawMeasurement read(std::size_t index) override;

 private:
  struct Meter {
    HardwareSerial* port;
    PZEM004Tv30 device;
  };

  std::vector<Meter> meters_;
  bool occupyConsolePort_;
};
