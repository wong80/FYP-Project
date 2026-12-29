#include "drivers/oled_screen.h"

#include <cstdint>

namespace {

constexpr std::uint8_t screenAddress = 0x3C;
constexpr std::int16_t heightOfSmallText = 8;

bool screenAnswers() {
  Wire.beginTransmission(screenAddress);
  return Wire.endTransmission() == 0;
}

}

bool OledScreen::show(const telemetry::ScreenPage& page) {
  started_ = screenAnswers() && (started_ || start());
  if (!started_) return false;
  std::int16_t y = 0;
  const auto print = [&](const std::string& text, std::uint8_t size) {
    display_.setTextSize(size);
    display_.setCursor(0, y);
    display_.print(text.c_str());
    y = static_cast<std::int16_t>(y + size * heightOfSmallText);
  };
  display_.clearDisplay();
  for (const auto& text : page.large) print(text, 2);
  for (const auto& text : page.small) print(text, 1);
  display_.display();
  return true;
}

bool OledScreen::start() {
  if (!display_.begin(SSD1306_SWITCHCAPVCC, screenAddress, false, false)) return false;
  display_.setTextColor(SSD1306_WHITE);
  display_.setTextWrap(false);
  return true;
}
