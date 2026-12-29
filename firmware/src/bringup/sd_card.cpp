#include "drivers/sd_card.h"

#include <Arduino.h>

#include "pins.h"

namespace {

constexpr const char* checkFile = "/check.txt";

void check(SdCard& card) {
  if (!card.mount()) {
    Serial.println("card: no answer");
    return;
  }
  Serial.printf("card: %u MB\n", static_cast<unsigned>(card.megabytes()));
  const bool written = card.append(checkFile, "written by check_sd_card\n");
  Serial.println(written ? "write: ok" : "write: failed");
  const bool readable = card.end(checkFile) == telemetry::FileEnd::completeLine;
  Serial.println(readable ? "read: ok" : "read: failed");
  card.unmount();
}

}

void setup() { Serial.begin(115200); }

void loop() {
  static SdCard card(pins::card);
  check(card);
  delay(5000);
}
