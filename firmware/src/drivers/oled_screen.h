#pragma once

#include <Adafruit_SSD1306.h>
#include <Wire.h>

#include "telemetry/ports.h"

class OledScreen : public telemetry::Screen {
 public:
  bool show(const telemetry::ScreenPage& page) override;

 private:
  bool start();

  Adafruit_SSD1306 display_{128, 64, &Wire, -1};
  bool started_ = false;
};
