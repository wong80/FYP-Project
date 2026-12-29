#pragma once

#include <cstdint>
#include <ostream>
#include <string>
#include <string_view>
#include <vector>

namespace simulator {

class JsonLine {
 public:
  JsonLine& text(std::string_view key, std::string_view value);
  JsonLine& number(std::string_view key, std::int64_t value);
  JsonLine& flag(std::string_view key, bool value);
  JsonLine& texts(std::string_view key, const std::vector<std::string>& values);
  JsonLine& numbers(std::string_view key, const std::vector<std::int64_t>& values);

  void print(std::ostream& out) const;

 private:
  void appendKey(std::string_view key);
  void appendText(std::string_view value);

  std::string body_;
};

}
