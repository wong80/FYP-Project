#include "telemetry/card_log.h"

namespace telemetry {

namespace {

using namespace std::chrono_literals;

constexpr Uptime timeBetweenMounts = 60s;

}

bool CardLog::mountWhenDue(Uptime now) {
  return mounted_ || (now >= nextMount_ && mount(now));
}

bool CardLog::mount(Uptime now) {
  nextMount_ = now + timeBetweenMounts;
  mounted_ = store_.mount();
  return mounted_;
}

bool CardLog::append(const LogFile& file, std::string_view row) {
  if (!mounted_) return false;
  const std::string path(file.path);
  const auto end = store_.end(path);
  std::string text;
  if (end == FileEnd::empty) text.append(file.header).append("\n");
  if (end == FileEnd::tornLine) text.append("\n");
  text.append(row).append("\n");
  const bool written = end && store_.append(path, text);
  if (!written) {
    store_.unmount();
    mounted_ = false;
  }
  return written;
}

}
