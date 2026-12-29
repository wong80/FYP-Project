#pragma once

#include <cstdint>
#include <map>
#include <string>

#include "Wire.h"

#define SSD1306_SWITCHCAPVCC 0x02
#define SSD1306_WHITE 1

class Adafruit_SSD1306 {
 public:
  Adafruit_SSD1306(std::uint8_t width, std::uint8_t height, TwoWire* wire, std::int8_t reset);

  bool begin(std::uint8_t voltage, std::uint8_t address, bool reset, bool startWire);
  void clearDisplay() { lines_.clear(); }
  void setTextColor(std::uint16_t) {}
  void setTextWrap(bool) {}
  void setTextSize(std::uint8_t size) { size_ = size; }
  void setCursor(std::int16_t, std::int16_t y) { y_ = y; }
  void print(const char* text) { lines_[y_] = std::to_string(size_) + ":" + text; }
  void display();

 private:
  std::map<int, std::string> lines_;
  int size_ = 1;
  int y_ = 0;
};
