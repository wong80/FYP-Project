#include "telemetry/queued_reading.h"

namespace telemetry {

QueuedReading::QueuedReading(const Reading& reading)
    : epoch_(static_cast<std::uint32_t>(reading.epoch)) {
  for (std::size_t index = 0; index < maxPhases; ++index) {
    const auto& phase = reading.phases[index];
    if (!phase) continue;
    decivolts_[index] = phase->decivolts;
    milliamps_[index] = phase->milliamps;
    deciwatts_[index] = phase->deciwatts;
    answeredBits_ = static_cast<std::uint16_t>(answeredBits_ | 1U << index);
  }
}

Reading QueuedReading::reading() const {
  Reading reading{epoch_, {}};
  for (std::size_t index = 0; index < maxPhases; ++index) {
    if ((answeredBits_ >> index & 1U) == 0) continue;
    reading.phases[index] = Measurement{decivolts_[index], milliamps_[index], deciwatts_[index]};
  }
  return reading;
}

}
