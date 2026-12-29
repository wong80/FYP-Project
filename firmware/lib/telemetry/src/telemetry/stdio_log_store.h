#pragma once

#include <optional>
#include <string>
#include <string_view>

#include "telemetry/ports.h"

namespace telemetry {

class StdioLogStore : public LogStore {
 public:
  explicit StdioLogStore(std::string root);

  std::optional<FileEnd> end(const std::string& path) override;
  bool append(const std::string& path, std::string_view text) override;

 private:
  std::string root_;
};

}
