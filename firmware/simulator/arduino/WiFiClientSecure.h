#pragma once

#include <cstdint>

class WiFiClientSecure {
 public:
  void setCACertBundle(const std::uint8_t* bundle);
  void setHandshakeTimeout(unsigned long seconds);
  void stop();
};
