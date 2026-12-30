#include "board.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdio>
#include <ctime>
#include <iostream>
#include <sstream>

#include "Adafruit_SSD1306.h"
#include "Arduino.h"
#include "HTTPClient.h"
#include "PZEM004Tv30.h"
#include "SD.h"
#include "SPI.h"
#include "WiFi.h"
#include "WiFiClientSecure.h"
#include "Wire.h"
#include "esp_log.h"
#include "esp_sntp.h"
#include "esp_system.h"
#include "esp_task_wdt.h"
#include "esp_timer.h"
#include "esp_wpa2.h"
#include "telemetry/civil_time.h"
#include "telemetry/clock_registers.h"

HardwareSerial Serial(0);
HardwareSerial Serial1(1);
HardwareSerial Serial2(2);
TwoWire Wire;
SPIClass SPI;
SDFS SD;
WiFiClass WiFi;

extern const std::uint8_t trustedRoots[] asm("_binary_x509_crt_bundle_start");
const std::uint8_t trustedRoots[] = {0, 0};

namespace board {

namespace {

constexpr int screenAddress = 0x3C;
constexpr int clockAddress = 0x68;
constexpr std::size_t clockSize = 19;
constexpr std::size_t clockStatus = 0x0F;
constexpr std::uint8_t lostPowerFlag = 0x80;
constexpr std::int64_t malaysianOffset = 8 * 3600;
sntp_sync_time_cb_t onTimeSync = nullptr;

void prepare(std::istream& in) {
  Board& board = state();
  std::string word;
  in >> word;
  if (word == "meter") {
    int rx = 0;
    int tx = 0;
    MeterValues values{};
    in >> rx >> tx >> values.volts >> values.amps >> values.watts;
    board.meters[{rx, tx}] = values;
  } else if (word == "stale") {
    int port = 0;
    in >> port;
    in >> board.staleBytes[port];
  } else if (word == "network") {
    in >> word;
    board.networks.insert(word);
  } else if (word == "ntp") {
    in >> board.networkEpochAtBoot;
  } else if (word == "screen") {
    board.i2cDevices.insert(screenAddress);
  } else if (word == "rtc") {
    board.i2cDevices.insert(clockAddress);
    in >> board.rtcLocalSeconds >> board.rtcLostPower;
  } else if (word == "rtc_reads_fail_from") {
    in >> board.rtcReadsFailFrom;
    board.rtcReadsFailFrom *= 1000;
  } else if (word == "card") {
    board.cardPresent = true;
  } else if (word == "type") {
    std::getline(in >> std::ws, word);
    for (const char character : word + "\n") board.typed.push_back(character);
  }
}

std::array<std::uint8_t, clockSize> clockContent() {
  std::array<std::uint8_t, clockSize> content{};
  const auto seconds = static_cast<std::int64_t>(state().milliseconds / 1000);
  const std::int64_t epoch = state().rtcLocalSeconds + seconds - malaysianOffset;
  const auto time = telemetry::registersFor(telemetry::malaysianTime(epoch));
  std::copy(time.begin(), time.end(), content.begin());
  content[clockStatus] = state().rtcLostPower ? lostPowerFlag | 0x08 : 0x08;
  return content;
}

void changeClock(std::size_t position, const std::vector<std::uint8_t>& bytes) {
  telemetry::ClockRegisters time{};
  if (position == 0 && bytes.size() == time.size()) {
    std::copy(bytes.begin(), bytes.end(), time.begin());
    const std::int64_t epoch = telemetry::epochFromMalaysianTime(telemetry::timeFrom(time));
    const auto seconds = static_cast<std::int64_t>(state().milliseconds / 1000);
    state().rtcLocalSeconds = epoch + malaysianOffset - seconds;
    say() << "rtc set " << telemetry::timestamp(epoch) << "\n";
  } else if (position == clockStatus && bytes.size() == 1) {
    state().rtcLostPower = (bytes[0] & lostPowerFlag) != 0;
    say() << "rtc status " << int{bytes[0]} << "\n";
  } else {
    say() << "rtc got a write it does not know\n";
  }
}

void answerTimeRequest() {
  Board& board = state();
  const bool wanted = board.networkTimeStarted && onTimeSync != nullptr;
  if (!wanted || board.networkEpochAtBoot == 0 || !WiFi.isConnected()) return;
  board.networkTimeStarted = false;
  timeval time{};
  time.tv_sec = static_cast<decltype(time.tv_sec)>(
      board.networkEpochAtBoot + static_cast<std::int64_t>(board.milliseconds / 1000));
  onTimeSync(&time);
}

}

Board& state() {
  static Board board;
  return board;
}

std::ostream& say() { return std::cout << state().milliseconds << ' '; }

}

using board::say;
using board::state;

bool reserveLoopStack(std::size_t bytes) {
  state().loopStack = bytes;
  return true;
}

unsigned long millis() { return static_cast<unsigned long>(state().milliseconds); }

void delay(std::uint32_t milliseconds) {
  state().milliseconds += milliseconds;
  board::answerTimeRequest();
}

void configTime(long offset, int summerTime, const char*, const char*, const char*) {
  say() << "ntp start offset=" << offset + summerTime << "\n";
  state().networkTimeStarted = true;
}

void HardwareSerial::begin(unsigned long baud, std::uint32_t, std::int8_t rx, std::int8_t tx) {
  isOpen_ = true;
  say() << "uart" << number_ << " begin " << baud << " rx=" << int{rx} << " tx=" << int{tx} << "\n";
}

void HardwareSerial::end() {
  isOpen_ = false;
  say() << "uart" << number_ << " end\n";
}

int HardwareSerial::available() {
  if (number_ == 0 && !state().typed.empty()) return static_cast<int>(state().typed.size());
  return static_cast<int>(state().staleBytes[number_]);
}

int HardwareSerial::read() {
  if (number_ == 0 && !state().typed.empty()) {
    const char character = state().typed.front();
    state().typed.pop_front();
    return character;
  }
  if (state().staleBytes[number_] == 0) return -1;
  --state().staleBytes[number_];
  return 0;
}

std::size_t HardwareSerial::write(const std::uint8_t* bytes, std::size_t size) {
  std::string& line = state().unfinishedLine[number_];
  for (const std::uint8_t* byte = bytes; byte != bytes + size; ++byte) {
    if (*byte != '\n') {
      line += static_cast<char>(*byte);
    } else {
      say() << "uart" << number_ << " text " << std::exchange(line, "") << "\n";
    }
  }
  return size;
}

std::size_t HardwareSerial::println(const char* text) { return write(text) + write("\n"); }

std::size_t HardwareSerial::printf(const char* format, ...) {
  std::array<char, 256> text{};
  va_list arguments;
  va_start(arguments, format);
  std::vsnprintf(text.data(), text.size(), format, arguments);
  va_end(arguments);
  return write(text.data());
}

void HardwareSerial::setDebugOutput(bool enabled) {
  if (!isOpen_) return;
  say() << "uart" << number_ << " debug " << enabled << "\n";
}

bool TwoWire::begin(int data, int clock, std::uint32_t frequency) {
  say() << "i2c begin data=" << data << " clock=" << clock << " " << frequency << "\n";
  return true;
}

void TwoWire::beginTransmission(std::uint8_t address) {
  address_ = address;
  sent_.clear();
}

std::size_t TwoWire::write(std::uint8_t content) { return write(&content, 1); }

std::size_t TwoWire::write(const std::uint8_t* bytes, std::size_t size) {
  sent_.insert(sent_.end(), bytes, bytes + size);
  return size;
}

std::uint8_t TwoWire::endTransmission() {
  if (state().i2cDevices.count(address_) == 0) return 2;
  if (address_ == board::clockAddress && !sent_.empty()) {
    position_ = sent_.front();
    sent_.erase(sent_.begin());
    if (!sent_.empty()) board::changeClock(position_, sent_);
  }
  return 0;
}

std::uint8_t TwoWire::requestFrom(std::uint8_t address, std::uint8_t size) {
  received_.clear();
  const bool answers = state().i2cDevices.count(address) == 1;
  if (!answers || state().milliseconds >= state().rtcReadsFailFrom) return 0;
  const auto content = board::clockContent();
  for (std::size_t index = position_; index < position_ + std::size_t{size}; ++index) {
    received_.push_back(content.at(index));
  }
  return size;
}

int TwoWire::read() {
  if (received_.empty()) return -1;
  const int content = received_.front();
  received_.erase(received_.begin());
  return content;
}

void SPIClass::begin(std::int8_t clock, std::int8_t miso, std::int8_t mosi, std::int8_t select) {
  say() << "spi begin clock=" << int{clock} << " miso=" << int{miso} << " mosi=" << int{mosi}
        << " select=" << int{select} << "\n";
}

bool SDFS::begin(std::uint8_t select, SPIClass&, std::uint32_t, const char* mountPoint) {
  say() << "sd mount select=" << int{select} << " at " << mountPoint << "\n";
  return state().cardPresent;
}

void SDFS::end() { say() << "sd unmount\n"; }

std::uint64_t SDFS::cardSize() { return state().cardPresent ? 7'948'206'080 : 0; }

void WiFiClass::persistent(bool enabled) { say() << "wifi persistent " << enabled << "\n"; }

bool WiFiClass::mode(wifi_mode_t) { return true; }

bool WiFiClass::setAutoReconnect(bool) { return true; }

wl_status_t WiFiClass::begin(const char* name, wpa2_auth_method_t, const char* identity,
                             const char* username, const char* password) {
  say() << "wifi enterprise " << name << " " << identity << " " << username << " " << password
        << "\n";
  state().joinedNetwork = name;
  state().joinedAt = state().milliseconds + 2000;
  return WL_IDLE_STATUS;
}

wl_status_t WiFiClass::begin(const char* name, const char* password) {
  say() << "wifi personal " << name << " " << (password == nullptr ? "(open)" : password) << "\n";
  state().joinedNetwork = name;
  state().joinedAt = state().milliseconds + 2000;
  return WL_IDLE_STATUS;
}

bool WiFiClass::disconnect(bool, bool) {
  say() << "wifi leave\n";
  state().joinedNetwork.clear();
  return true;
}

bool WiFiClass::isConnected() {
  return state().networks.count(state().joinedNetwork) == 1 &&
         state().milliseconds >= state().joinedAt;
}

void WiFiClientSecure::setCACertBundle(const std::uint8_t* bundle) {
  say() << "tls bundle " << (bundle != nullptr) << "\n";
}

void WiFiClientSecure::setHandshakeTimeout(unsigned long seconds) {
  say() << "tls handshake timeout " << seconds << "\n";
}

void WiFiClientSecure::stop() { say() << "tls stop\n"; }

bool HTTPClient::begin(WiFiClientSecure&, String url) {
  url_ = url.c_str();
  return true;
}

void HTTPClient::addHeader(const String&, const String&) {}

int HTTPClient::sendRequest(const char* method, std::uint8_t* payload, std::size_t size) {
  say() << "http " << method << " " << url_ << " "
        << std::string(reinterpret_cast<const char*>(payload), size) << "\n";
  status_ = std::string(method) == "POST" ? 200 : 204;
  return status_;
}

String HTTPClient::getString() {
  if (status_ == 200) return R"({"localId": "device-uid", "idToken": "token-1"})";
  say() << "http waits for a body that never comes\n";
  delay(5000);
  return "";
}

Adafruit_SSD1306::Adafruit_SSD1306(std::uint8_t, std::uint8_t, TwoWire*, std::int8_t) {}

bool Adafruit_SSD1306::begin(std::uint8_t, std::uint8_t address, bool, bool) {
  say() << "screen begin " << int{address} << "\n";
  return true;
}

void Adafruit_SSD1306::display() {
  say() << "screen";
  for (const auto& [y, text] : lines_) std::cout << " |" << y << ":" << text;
  std::cout << "\n";
}

PZEM004Tv30::PZEM004Tv30(HardwareSerial& port, std::uint8_t rx, std::uint8_t tx)
    : port_(&port), rx_(rx), tx_(tx) {
  port.begin(9600, SERIAL_8N1, static_cast<std::int8_t>(rx), static_cast<std::int8_t>(tx));
}

float PZEM004Tv30::voltage() {
  const auto meter = state().meters.find({rx_, tx_});
  if (port_->available() > 0) say() << "meter reads a stale reply\n";
  if (millis() < 200) say() << "meter read too early\n";
  delay(100);
  return meter == state().meters.end() ? NAN : meter->second.volts;
}

float PZEM004Tv30::current() {
  const auto meter = state().meters.find({rx_, tx_});
  return meter == state().meters.end() ? 0.0F : meter->second.amps;
}

float PZEM004Tv30::power() {
  const auto meter = state().meters.find({rx_, tx_});
  return meter == state().meters.end() ? 0.0F : meter->second.watts;
}

std::int64_t esp_timer_get_time() { return static_cast<std::int64_t>(state().milliseconds) * 1000; }

void esp_log_level_set(const char* tag, esp_log_level_t level) {
  say() << "log level " << tag << " " << level << "\n";
}

esp_reset_reason_t esp_reset_reason() { return ESP_RST_BROWNOUT; }

int esp_task_wdt_init(std::uint32_t seconds, bool panic) {
  say() << "watchdog " << seconds << " restarts=" << panic << "\n";
  return 0;
}

int esp_task_wdt_add(void*) {
  say() << "watchdog watches this task\n";
  return 0;
}

int esp_task_wdt_reset() {
  ++state().watchdogFeeds;
  return 0;
}

int esp_wifi_sta_wpa2_ent_set_ca_cert(const unsigned char* certificate, int length) {
  say() << "wifi certificate of " << length << " bytes ends with " << int{certificate[length - 1]}
        << "\n";
  return 0;
}

int esp_wifi_sta_wpa2_ent_disable() {
  say() << "wifi enterprise off\n";
  return 0;
}

void sntp_set_time_sync_notification_cb(sntp_sync_time_cb_t callback) {
  board::onTimeSync = callback;
}

int main(int argumentCount, char** arguments) {
  const std::uint64_t seconds = argumentCount > 1 ? std::stoull(arguments[1]) : 0;
  for (std::string line; std::getline(std::cin, line);) {
    std::istringstream words(line);
    board::prepare(words);
  }
  say() << "setup\n";
  setup();
  say() << "loop\n";
  std::uint64_t passes = 0;
  for (; state().milliseconds < seconds * 1000; ++passes) loop();
  say() << "stack " << state().loopStack << "\n";
  say() << "finished after " << passes << " passes and " << state().watchdogFeeds << " feeds\n";
  return 0;
}
