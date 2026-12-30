#pragma once

#include <string>
#include <vector>

namespace telemetry {

struct Notice {
  std::string event;
  std::string detail;
};

using Notices = std::vector<Notice>;

}
