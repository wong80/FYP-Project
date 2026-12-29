#pragma once

#include <cstdint>

class SPIClass {
 public:
  void begin(std::int8_t clock, std::int8_t miso, std::int8_t mosi, std::int8_t select);
};

extern SPIClass SPI;
