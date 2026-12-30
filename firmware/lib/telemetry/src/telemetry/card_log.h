#pragma once

#include <string>
#include <string_view>

#include "telemetry/ports.h"

namespace telemetry {

struct LogFile {
  std::string_view path;
  std::string_view header;
};

class CardLog {
 public:
  explicit CardLog(LogStore& store) : store_(store) {}

  bool mountWhenDue(Uptime now);
  bool mount(Uptime now);
  bool append(const LogFile& file, std::string_view row);

 private:
  LogStore& store_;
  Uptime nextMount_{0};
  bool mounted_ = false;
};

}
