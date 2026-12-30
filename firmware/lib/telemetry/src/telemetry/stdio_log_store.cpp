#include "telemetry/stdio_log_store.h"

#include <cerrno>
#include <cstdio>
#include <memory>
#include <utility>

namespace telemetry {

namespace {

struct CloseFile {
  void operator()(std::FILE* file) const { std::fclose(file); }
};

using File = std::unique_ptr<std::FILE, CloseFile>;

}

StdioLogStore::StdioLogStore(std::string root) : root_(std::move(root)) {}

std::optional<FileEnd> StdioLogStore::end(const std::string& path) {
  errno = 0;
  const File file(std::fopen((root_ + path).c_str(), "rb"));
  if (!file) return errno == ENOENT ? std::optional(FileEnd::empty) : std::nullopt;
  if (std::fseek(file.get(), 0, SEEK_END) != 0) return std::nullopt;
  const long size = std::ftell(file.get());
  if (size < 0) return std::nullopt;
  if (size == 0) return FileEnd::empty;
  if (std::fseek(file.get(), size - 1, SEEK_SET) != 0) return std::nullopt;
  const int last = std::fgetc(file.get());
  if (last == EOF) return std::nullopt;
  return last == '\n' ? FileEnd::completeLine : FileEnd::tornLine;
}

bool StdioLogStore::append(const std::string& path, std::string_view text) {
  File file(std::fopen((root_ + path).c_str(), "ab"));
  if (!file) return false;
  const bool written = std::fwrite(text.data(), 1, text.size(), file.get()) == text.size();
  const bool flushed = std::fflush(file.get()) == 0;
  const bool closed = std::fclose(file.release()) == 0;
  return written && flushed && closed;
}

}
