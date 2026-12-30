#include "telemetry/json.h"

namespace telemetry {

namespace {

constexpr std::string_view spaces = " \t\r\n";

class JsonTexts {
 public:
  explicit JsonTexts(std::string_view json) : rest_(json) {}

  std::optional<std::string> valueNamed(std::string_view name) {
    while (skipTo('"')) {
      const auto text = takeText();
      if (!text) return std::nullopt;
      const bool isWantedName = *text == name && nextIs(':');
      if (!isWantedName) continue;
      rest_.remove_prefix(1);
      if (nextIs('"')) return takeText();
    }
    return std::nullopt;
  }

 private:
  bool skipTo(char character) {
    const std::size_t position = rest_.find(character);
    rest_.remove_prefix(position == std::string_view::npos ? rest_.size() : position);
    return !rest_.empty();
  }

  bool nextIs(char character) {
    const std::size_t position = rest_.find_first_not_of(spaces);
    rest_.remove_prefix(position == std::string_view::npos ? rest_.size() : position);
    return !rest_.empty() && rest_.front() == character;
  }

  std::optional<std::string> takeText() {
    std::string text;
    for (std::size_t index = 1; index < rest_.size(); ++index) {
      if (rest_[index] == '"') {
        rest_.remove_prefix(index + 1);
        return text;
      }
      if (rest_[index] == '\\' && index + 1 < rest_.size()) {
        ++index;
        text += unescaped(rest_[index]);
        if (rest_[index] == 'u') index += 4;
      } else {
        text += rest_[index];
      }
    }
    return std::nullopt;
  }

  static char unescaped(char character) {
    switch (character) {
      case 'b':
        return '\b';
      case 'f':
        return '\f';
      case 'n':
        return '\n';
      case 'r':
        return '\r';
      case 't':
        return '\t';
      case 'u':
        return '?';
      default:
        return character;
    }
  }

  std::string_view rest_;
};

}

std::string jsonText(std::string_view text) {
  constexpr std::string_view hexDigits = "0123456789abcdef";
  std::string quoted = "\"";
  for (const char character : text) {
    const auto code = static_cast<unsigned char>(character);
    if (code < 0x20) {
      quoted += "\\u00";
      quoted += hexDigits[code / 16];
      quoted += hexDigits[code % 16];
    } else {
      if (character == '"' || character == '\\') quoted += '\\';
      quoted += character;
    }
  }
  return quoted + '"';
}

std::optional<std::string> findJsonText(std::string_view json, std::string_view name) {
  return JsonTexts(json).valueNamed(name);
}

}
