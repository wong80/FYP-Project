#include "drivers/sd_card.h"

#include <SD.h>
#include <SPI.h>

namespace {

constexpr const char* mountPoint = "/sd";
constexpr std::uint32_t busFrequency = 4'000'000;
constexpr std::uint64_t bytesPerMegabyte = 1024 * 1024;

}

SdCard::SdCard(const pins::CardPins& wiring) : StdioLogStore(mountPoint), wiring_(wiring) {}

bool SdCard::mount() {
  SPI.begin(static_cast<std::int8_t>(wiring_.clock), static_cast<std::int8_t>(wiring_.miso),
            static_cast<std::int8_t>(wiring_.mosi), static_cast<std::int8_t>(wiring_.select));
  return SD.begin(static_cast<std::uint8_t>(wiring_.select), SPI, busFrequency, mountPoint);
}

void SdCard::unmount() { SD.end(); }

std::uint32_t SdCard::megabytes() const {
  return static_cast<std::uint32_t>(SD.cardSize() / bytesPerMegabyte);
}
