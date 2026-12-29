#include <Arduino.h>

#include <cmath>

#include "drivers/pzem_meters.h"
#include "pins.h"

namespace {

constexpr int otherReceivePinOfMeter3 = pins::meter3.receive == 13 ? 14 : 13;

void check(int number, const pins::UartPins& wiring) {
  PzemMeters meter({{Serial1, wiring}});
  const auto measured = meter.read(0);
  Serial.printf("meter %d on RX %d, TX %d: ", number, wiring.receive, wiring.transmit);
  if (std::isnan(measured.volts)) {
    Serial.println("no answer");
  } else {
    Serial.printf("%.1f V, %.3f A, %.1f W\n", static_cast<double>(measured.volts),
                  static_cast<double>(measured.amps), static_cast<double>(measured.watts));
  }
}

}

void setup() { Serial.begin(115200); }

void loop() {
  check(1, pins::meter1);
  check(2, pins::meter2);
  check(3, pins::meter3);
  check(3, {otherReceivePinOfMeter3, pins::meter3.transmit});
  delay(2000);
}
