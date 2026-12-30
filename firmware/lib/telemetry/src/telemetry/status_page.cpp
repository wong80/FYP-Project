#include "telemetry/status_page.h"

#include <string>

#include "telemetry/civil_time.h"
#include "telemetry/network_supervisor.h"

namespace telemetry {

namespace {

constexpr std::string_view silent = "---";

std::array<std::string, 3> valuesOf(const std::optional<Measurement>& measurement) {
  if (!measurement) return {std::string(silent), std::string(silent), std::string(silent)};
  return {volts(*measurement) + 'V', amps(*measurement) + 'A', watts(*measurement) + 'W'};
}

std::array<std::string, 3> voltagesOf(const Phases& phases) {
  std::array<std::string, 3> lines;
  for (std::size_t index = 0; index < phases.size(); ++index) {
    lines[index] = std::to_string(index + 1) + ": " + valuesOf(phases[index])[0];
  }
  return lines;
}

std::string clockAndNetwork(const DeviceStatus& status) {
  const std::string clock = status.epoch ? timestamp(*status.epoch).substr(11, 5) : "CLOCK NOT SET";
  return clock + ' ' + std::string(status.network ? nameOf(*status.network) : "offline");
}

std::string cardAndQueue(const DeviceStatus& status) {
  const std::string card = status.cardWorks ? "SD ok " : "SD ERROR ";
  if (!status.waitingReadings) return card + "upload off";
  return card + "queue " + std::to_string(*status.waitingReadings);
}

}

ScreenPage statusPage(const DeviceStatus& status) {
  return {status.phaseCount == 1 ? valuesOf(status.phases[0]) : voltagesOf(status.phases),
          {clockAndNetwork(status), cardAndQueue(status)}};
}

}
