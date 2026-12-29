#pragma once

#include <cstdarg>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string>

#define SERIAL_8N1 0x800001c
#define SET_LOOP_TASK_STACK_SIZE(size) \
  [[maybe_unused]] static const bool loopStackIsReserved = reserveLoopStack(size);

bool reserveLoopStack(std::size_t bytes);
unsigned long millis();
void delay(std::uint32_t milliseconds);
void configTime(long offset, int daylight, const char* first, const char* second = nullptr,
                const char* third = nullptr);
void setup();
void loop();

class String {
 public:
  String(const char* text = "") : text_(text) {}
  const char* c_str() const { return text_.c_str(); }

 private:
  std::string text_;
};

class HardwareSerial {
 public:
  explicit constexpr HardwareSerial(int number) : number_(number) {}

  void begin(unsigned long baud, std::uint32_t config = SERIAL_8N1, std::int8_t rx = -1,
             std::int8_t tx = -1);
  void end();
  int available();
  int read();
  std::size_t write(const std::uint8_t* bytes, std::size_t size);
  std::size_t print(const char* text) { return write(text); }
  std::size_t println(const char* text = "");
  std::size_t printf(const char* format, ...) __attribute__((format(printf, 2, 3)));
  void setDebugOutput(bool enabled);

 private:
  std::size_t write(const char* text) {
    return write(reinterpret_cast<const std::uint8_t*>(text), std::strlen(text));
  }

  int number_;
  bool isOpen_ = false;
};

extern HardwareSerial Serial;
extern HardwareSerial Serial1;
extern HardwareSerial Serial2;
