#pragma once

#include <cstdint>

#include "Arduino.h"

class PZEM004Tv30 {
 public:
  PZEM004Tv30(HardwareSerial& port, std::uint8_t rx, std::uint8_t tx);

  float voltage();
  float current();
  float power();

 private:
  HardwareSerial* port_;
  int rx_;
  int tx_;
};
