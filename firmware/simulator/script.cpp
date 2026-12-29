#include "script.h"

#include <map>
#include <sstream>
#include <stdexcept>

namespace simulator {

milliseconds parseDuration(const std::string& text) {
  static const std::map<std::string, long long> millisecondsPerUnit{
      {"ms", 1}, {"s", 1000}, {"m", 60'000}, {"h", 3'600'000}, {"d", 86'400'000}};
  std::size_t unitStart = 0;
  const long long amount = std::stoll(text, &unitStart);
  const auto unit = millisecondsPerUnit.find(text.substr(unitStart));
  if (unit == millisecondsPerUnit.end()) throw std::invalid_argument("duration: " + text);
  return milliseconds(amount * unit->second);
}

std::vector<Step> readScript(std::istream& in) {
  std::vector<Step> steps;
  milliseconds cursor{0};
  std::string line;
  while (std::getline(in, line)) {
    std::istringstream words(line);
    std::vector<std::string> step;
    for (std::string word; words >> word;) step.push_back(word);
    if (step.empty()) continue;
    if (step.front() == "advance") {
      cursor += parseDuration(step.at(1));
    } else {
      steps.push_back({cursor, step});
    }
  }
  steps.push_back({cursor, {"end"}});
  return steps;
}

}
