#pragma once

#include <string_view>

#include "telemetry/ports.h"

class SerialConsole : public telemetry::Console {
 public:
  void print(std::string_view line) override;

 private:
  bool started_ = false;
};
