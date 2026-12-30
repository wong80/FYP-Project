#include "telemetry/reading_format.h"

#include "telemetry/civil_time.h"
#include "telemetry/json.h"
#include "telemetry/text.h"

namespace telemetry {

namespace {

std::string momentColumns(const Moment& moment) {
  const std::string time =
      moment.epoch ? std::to_string(*moment.epoch) + ',' + timestamp(*moment.epoch) : ",";
  return time + ',' + std::to_string(moment.uptime.count());
}

std::string csvText(std::string_view text) {
  if (text.find_first_of(",\"\r\n") == std::string_view::npos) return std::string(text);
  std::string quoted = "\"";
  for (const char character : text) {
    if (character == '"') quoted += '"';
    quoted += character;
  }
  return quoted + '"';
}

}

std::string volts(const Measurement& measurement) { return fixedPoint(measurement.decivolts, 1); }

std::string amps(const Measurement& measurement) { return fixedPoint(measurement.milliamps, 3); }

std::string watts(const Measurement& measurement) { return fixedPoint(measurement.deciwatts, 1); }

std::string readingRow(const Moment& moment, const Phases& phases) {
  std::string row = momentColumns(moment);
  for (const auto& phase : phases) {
    row += phase ? ',' + volts(*phase) + ',' + amps(*phase) + ',' + watts(*phase) : ",,,";
  }
  return row;
}

std::string readingJson(std::int64_t epoch, const Phases& phases) {
  std::string json = "{\"timestamp\":" + jsonText(timestamp(epoch));
  char number = '1';
  for (const auto& phase : phases) {
    if (phase) {
      json += std::string(",\"voltage") + number + "\":" + volts(*phase);
      json += std::string(",\"current") + number + "\":" + amps(*phase);
      json += std::string(",\"power") + number + "\":" + watts(*phase);
    }
    ++number;
  }
  return json + '}';
}

std::string eventRow(const Moment& moment, std::string_view event, std::string_view detail) {
  return momentColumns(moment) + ',' + csvText(event) + ',' + csvText(detail);
}

}
