#pragma once

#include <array>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>

#include "telemetry/civil_time.h"

namespace telemetry {

using Uptime = std::chrono::milliseconds;

class SteadyClock {
 public:
  virtual ~SteadyClock() = default;
  virtual Uptime now() = 0;
};

struct RtcReading {
  CivilTime malaysianTime;
  bool lostPower;
};

class RealTimeClock {
 public:
  virtual ~RealTimeClock() = default;
  virtual std::optional<RtcReading> read() = 0;
  virtual bool write(const CivilTime& malaysianTime) = 0;
};

class NetworkTime {
 public:
  virtual ~NetworkTime() = default;
  virtual std::optional<std::int64_t> takeSyncedEpoch() = 0;
};

struct RawMeasurement {
  float volts;
  float amps;
  float watts;
};

class Meters {
 public:
  virtual ~Meters() = default;
  virtual std::size_t count() const = 0;
  virtual bool occupyConsolePort() const = 0;
  virtual RawMeasurement read(std::size_t index) = 0;
};

enum class FileEnd { empty, completeLine, tornLine };

class LogStore {
 public:
  virtual ~LogStore() = default;
  virtual bool mount() = 0;
  virtual void unmount() = 0;
  virtual std::optional<FileEnd> end(const std::string& path) = 0;
  virtual bool append(const std::string& path, std::string_view text) = 0;
};

enum class WifiNetwork { eduroam, privateNetwork };

class WifiRadio {
 public:
  virtual ~WifiRadio() = default;
  virtual void join(WifiNetwork network) = 0;
  virtual void leave() = 0;
  virtual bool connected() = 0;
};

struct HttpRequest {
  std::string method;
  std::string url;
  std::string body;
};

struct HttpResponse {
  int status;
  std::string body;
};

class HttpClient {
 public:
  virtual ~HttpClient() = default;
  virtual HttpResponse send(const HttpRequest& request) = 0;
  virtual void close() = 0;
};

struct ScreenPage {
  std::array<std::string, 3> large;
  std::array<std::string, 2> small;

  bool operator==(const ScreenPage& other) const {
    return large == other.large && small == other.small;
  }
};

class Screen {
 public:
  virtual ~Screen() = default;
  virtual bool show(const ScreenPage& page) = 0;
};

class Watchdog {
 public:
  virtual ~Watchdog() = default;
  virtual void feed() = 0;
};

class Console {
 public:
  virtual ~Console() = default;
  virtual void print(std::string_view line) = 0;
};

}
