#include "json_line.h"

namespace simulator {

JsonLine& JsonLine::text(std::string_view key, std::string_view value) {
  appendKey(key);
  appendText(value);
  return *this;
}

JsonLine& JsonLine::number(std::string_view key, std::int64_t value) {
  appendKey(key);
  body_ += std::to_string(value);
  return *this;
}

JsonLine& JsonLine::flag(std::string_view key, bool value) {
  appendKey(key);
  body_ += value ? "true" : "false";
  return *this;
}

JsonLine& JsonLine::texts(std::string_view key, const std::vector<std::string>& values) {
  appendKey(key);
  body_ += '[';
  for (const std::string& value : values) {
    if (body_.back() != '[') body_ += ',';
    appendText(value);
  }
  body_ += ']';
  return *this;
}

JsonLine& JsonLine::numbers(std::string_view key, const std::vector<std::int64_t>& values) {
  appendKey(key);
  body_ += '[';
  for (const std::int64_t value : values) {
    if (body_.back() != '[') body_ += ',';
    body_ += std::to_string(value);
  }
  body_ += ']';
  return *this;
}

void JsonLine::print(std::ostream& out) const { out << '{' << body_ << "}\n"; }

void JsonLine::appendKey(std::string_view key) {
  if (!body_.empty()) body_ += ',';
  appendText(key);
  body_ += ':';
}

void JsonLine::appendText(std::string_view value) {
  constexpr std::string_view hex = "0123456789abcdef";
  body_ += '"';
  for (const char character : value) {
    const auto code = static_cast<unsigned char>(character);
    if (code < 0x20 || character == '"' || character == '\\') {
      body_ += "\\u00";
      body_ += hex[code / 16];
      body_ += hex[code % 16];
    } else {
      body_ += character;
    }
  }
  body_ += '"';
}

}
