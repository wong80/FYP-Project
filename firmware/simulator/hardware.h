#pragma once

#include <optional>
#include <string>
#include <string_view>

#include "telemetry/ports.h"
#include "telemetry/stdio_log_store.h"
#include "world.h"

namespace simulator {

class FakeSteadyClock : public telemetry::SteadyClock {
 public:
  explicit FakeSteadyClock(World& world) : world_(world) {}
  telemetry::Uptime now() override { return world_.uptime(); }

 private:
  World& world_;
};

class FakeRtc : public telemetry::RealTimeClock {
 public:
  explicit FakeRtc(World& world) : world_(world) {}
  std::optional<telemetry::RtcReading> read() override;
  bool write(const telemetry::CivilTime& malaysianTime) override;

 private:
  World& world_;
};

class FakeNetworkTime : public telemetry::NetworkTime {
 public:
  explicit FakeNetworkTime(World& world) : world_(world) {}
  std::optional<std::int64_t> takeSyncedEpoch() override;

 private:
  World& world_;
};

class FakeMeters : public telemetry::Meters {
 public:
  explicit FakeMeters(World& world) : world_(world) {}
  std::size_t count() const override { return world_.setup.phases; }
  bool occupyConsolePort() const override { return world_.setup.phases == 3; }
  telemetry::RawMeasurement read(std::size_t index) override;

 private:
  World& world_;
};

class FakeCard : public telemetry::StdioLogStore {
 public:
  explicit FakeCard(World& world)
      : telemetry::StdioLogStore(world.cardFolder.string()), world_(world) {}
  bool mount() override;
  void unmount() override { mounted_ = false; }
  std::optional<telemetry::FileEnd> end(const std::string& path) override;
  bool append(const std::string& path, std::string_view text) override;

 private:
  bool usable() const { return mounted_ && world_.card.present; }

  World& world_;
  bool mounted_ = false;
};

class FakeWifi : public telemetry::WifiRadio {
 public:
  explicit FakeWifi(World& world) : world_(world) {}
  void join(telemetry::WifiNetwork network) override;
  void leave() override { world_.network.joined.reset(); }
  bool connected() override { return world_.connected(); }

 private:
  World& world_;
};

class FakeHttp : public telemetry::HttpClient {
 public:
  explicit FakeHttp(World& world) : world_(world) {}
  telemetry::HttpResponse send(const telemetry::HttpRequest& request) override;
  void close() override {}

 private:
  telemetry::HttpResponse exchange(const telemetry::HttpRequest& request);

  World& world_;
};

class FakeScreen : public telemetry::Screen {
 public:
  explicit FakeScreen(World& world) : world_(world) {}
  bool show(const telemetry::ScreenPage& page) override;

 private:
  World& world_;
};

class FakeWatchdog : public telemetry::Watchdog {
 public:
  explicit FakeWatchdog(World& world) : world_(world) {}
  void feed() override { world_.feedWatchdog(milliseconds{120'000}); }

 private:
  World& world_;
};

class FakeConsole : public telemetry::Console {
 public:
  explicit FakeConsole(World& world) : world_(world) {}
  void print(std::string_view text) override {
    world_.report("console", [&](JsonLine& line) { line.text("text", text); });
  }

 private:
  World& world_;
};

}
