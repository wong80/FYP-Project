#include "drivers/serial_console.h"

#include <Arduino.h>

#include <string>

void SerialConsole::print(std::string_view line) {
  if (!started_) Serial.begin(115200);
  started_ = true;
  Serial.println(std::string(line).c_str());
}
