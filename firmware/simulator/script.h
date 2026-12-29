#pragma once

#include <chrono>
#include <istream>
#include <string>
#include <vector>

namespace simulator {

using std::chrono::milliseconds;

struct Step {
  milliseconds at;
  std::vector<std::string> words;
};

milliseconds parseDuration(const std::string& text);
std::vector<Step> readScript(std::istream& in);

}
