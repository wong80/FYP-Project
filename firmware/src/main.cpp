#include <Arduino.h>
#include <Wire.h>

#include <vector>

#include "credentials.h"
#include "drivers/ds3231_clock.h"
#include "drivers/esp_wifi_radio.h"
#include "drivers/https_client.h"
#include "drivers/loop_watchdog.h"
#include "drivers/oled_screen.h"
#include "drivers/pzem_meters.h"
#include "drivers/reset_reason.h"
#include "drivers/sd_card.h"
#include "drivers/serial_console.h"
#include "drivers/sntp_time.h"
#include "drivers/uptime_clock.h"
#include "pins.h"
#include "telemetry/recorder.h"

SET_LOOP_TASK_STACK_SIZE(16 * 1024)

namespace {

constexpr std::uint32_t millisecondsBetweenPasses = 100;

std::vector<MeterPort> meterPorts() {
  if (METER_COUNT == 1) return {{Serial1, pins::meter1}};
  return {{Serial, pins::meter1}, {Serial1, pins::meter2}, {Serial2, pins::meter3}};
}

telemetry::Settings settingsFrom(const Credentials& credentials) {
  telemetry::Settings settings{{}, credentials.firebase};
  if (credentials.eduroam) settings.networks.push_back(telemetry::WifiNetwork::eduroam);
  if (credentials.privateNetwork) {
    settings.networks.push_back(telemetry::WifiNetwork::privateNetwork);
  }
  return settings;
}

telemetry::Recorder& recorder() {
  static const Credentials credentials = readCredentials();
  static LoopWatchdog watchdog;
  static UptimeClock clock;
  static Ds3231Clock rtc;
  static SntpTime networkTime;
  static PzemMeters meters(meterPorts());
  static SdCard card(pins::card);
  static EspWifiRadio wifi(credentials);
  static HttpsClient http;
  static OledScreen screen;
  static SerialConsole console;
  static telemetry::Recorder recorder(
      {clock, rtc, networkTime, meters, card, wifi, http, screen, watchdog, console},
      settingsFrom(credentials));
  return recorder;
}

}

void setup() {
  Wire.begin(pins::i2c.data, pins::i2c.clock, 100000);
  recorder().start(resetReason());
}

void loop() {
  recorder().pass();
  delay(millisecondsBetweenPasses);
}
