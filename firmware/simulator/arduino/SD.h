#pragma once

#include <cstdint>

#include "SPI.h"

class SDFS {
 public:
  bool begin(std::uint8_t select, SPIClass& spi, std::uint32_t frequency, const char* mountPoint);
  void end();
  std::uint64_t cardSize();
};

extern SDFS SD;
