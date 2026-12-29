#pragma once

#include <cstdint>

#include "Arduino.h"
#include "WiFiClientSecure.h"

#define HTTP_CODE_NO_CONTENT 204

class HTTPClient {
 public:
  bool begin(WiFiClientSecure& client, String url);
  void end() {}
  void setReuse(bool) {}
  void setConnectTimeout(std::int32_t) {}
  void setTimeout(std::uint16_t) {}
  void addHeader(const String& name, const String& value);
  int sendRequest(const char* method, std::uint8_t* payload, std::size_t size);
  String getString();

 private:
  std::string url_;
  int status_ = 0;
};
