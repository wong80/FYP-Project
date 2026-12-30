#include "drivers/pzem_meters.h"

#include <esp_log.h>

#include <algorithm>
#include <cmath>
#include <cstdint>

namespace {

constexpr std::uint32_t libraryAnswersFromMemoryUntil = 200;

bool isConsole(const MeterPort& meter) { return &meter.port == &Serial; }

void silenceSystemMessages() { esp_log_level_set("*", ESP_LOG_NONE); }

void silenceErrorsOfTheCore(HardwareSerial& openPort) { openPort.setDebugOutput(false); }

void waitUntilLibraryAsksTheMeter() {
  const auto uptime = static_cast<std::uint32_t>(millis());
  if (uptime <= libraryAnswersFromMemoryUntil) delay(libraryAnswersFromMemoryUntil - uptime + 1);
}

void dropOldBytes(HardwareSerial& port) {
  while (port.available() > 0) port.read();
}

}

PzemMeters::PzemMeters(const std::vector<MeterPort>& ports)
    : occupyConsolePort_(std::any_of(ports.begin(), ports.end(), isConsole)) {
  if (occupyConsolePort_) silenceSystemMessages();
  for (const auto& [port, wiring] : ports) {
    const auto receive = static_cast<std::uint8_t>(wiring.receive);
    const auto transmit = static_cast<std::uint8_t>(wiring.transmit);
    meters_.push_back({&port, PZEM004Tv30(port, receive, transmit)});
    silenceErrorsOfTheCore(port);
  }
  waitUntilLibraryAsksTheMeter();
}

telemetry::RawMeasurement PzemMeters::read(std::size_t index) {
  Meter& meter = meters_.at(index);
  dropOldBytes(*meter.port);
  const float volts = meter.device.voltage();
  if (std::isnan(volts)) return {NAN, NAN, NAN};
  return {volts, meter.device.current(), meter.device.power()};
}
