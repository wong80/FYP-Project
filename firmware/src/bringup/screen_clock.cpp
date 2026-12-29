#include <Arduino.h>
#include <Wire.h>

#include <cstdio>
#include <optional>
#include <string>

#include "drivers/ds3231_clock.h"
#include "drivers/oled_screen.h"
#include "pins.h"
#include "telemetry/civil_time.h"

namespace {

std::string dateAndTime(const telemetry::CivilTime& time) {
  std::string text = telemetry::timestamp(telemetry::epochFromMalaysianTime(time)).substr(0, 19);
  text[10] = ' ';
  return text;
}

std::optional<telemetry::CivilTime> parse(const std::string& typed) {
  telemetry::CivilTime time{};
  const int found = std::sscanf(typed.c_str(), "%4d-%2d-%2d %2d:%2d:%2d", &time.year, &time.month,
                                &time.day, &time.hour, &time.minute, &time.second);
  const bool plausible = time.year >= 2025 && time.year <= 2099 && telemetry::isValid(time);
  return found == 6 && plausible ? std::optional(time) : std::nullopt;
}

std::optional<std::string> takeTypedLine() {
  static std::string typed;
  while (Serial.available() > 0) {
    const auto character = static_cast<char>(Serial.read());
    if (character != '\n' && character != '\r') {
      typed += character;
    } else if (!typed.empty()) {
      return std::exchange(typed, "");
    }
  }
  return std::nullopt;
}

void setClock(Ds3231Clock& clock, const std::string& typed) {
  if (const auto time = parse(typed)) {
    Serial.println(clock.write(*time) ? "clock: set" : "clock: no answer");
  } else {
    Serial.println("type the Malaysian time as YYYY-MM-DD HH:MM:SS");
  }
}

std::string describe(const std::optional<telemetry::RtcReading>& reading) {
  if (!reading) return "no answer";
  if (!telemetry::isValid(reading->malaysianTime)) return "holds no time and must be set";
  const std::string time = dateAndTime(reading->malaysianTime);
  return reading->lostPower ? time + ", but it lost power and must be set" : time;
}

telemetry::ScreenPage pageWith(const std::string& description) {
  if (description.size() < 19) return {{"CLOCK", description, ""}, {"", ""}};
  return {{description.substr(11, 8), "", ""}, {description.substr(0, 10), ""}};
}

}

void setup() {
  Serial.begin(115200);
  Wire.begin(pins::i2c.data, pins::i2c.clock, 100000);
}

void loop() {
  static Ds3231Clock clock;
  static OledScreen screen;
  if (const auto typed = takeTypedLine()) setClock(clock, *typed);
  const std::string description = describe(clock.read());
  Serial.printf("clock: %s\n", description.c_str());
  const bool shown = screen.show(pageWith(description));
  Serial.println(shown ? "screen: shows the same time" : "screen: no answer");
  delay(1000);
}
