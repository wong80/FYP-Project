#pragma once

#include <cstdint>

#include "pins.h"
#include "telemetry/stdio_log_store.h"

class SdCard : public telemetry::StdioLogStore {
 public:
  explicit SdCard(const pins::CardPins& wiring);

  bool mount() override;
  void unmount() override;
  std::uint32_t megabytes() const;

 private:
  pins::CardPins wiring_;
};
