#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <vector>

class TwoWire {
 public:
  bool begin(int data, int clock, std::uint32_t frequency);
  void beginTransmission(std::uint8_t address);
  std::size_t write(std::uint8_t content);
  std::size_t write(const std::uint8_t* bytes, std::size_t size);
  std::uint8_t endTransmission();
  std::uint8_t requestFrom(std::uint8_t address, std::uint8_t size);
  int read();

 private:
  std::uint8_t address_ = 0;
  std::uint8_t position_ = 0;
  std::vector<std::uint8_t> sent_;
  std::vector<std::uint8_t> received_;
};

extern TwoWire Wire;
