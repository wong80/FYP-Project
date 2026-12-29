#include <functional>
#include <iostream>
#include <map>
#include <sstream>
#include <string>

#include "json_line.h"
#include "telemetry/civil_time.h"

namespace {

using simulator::JsonLine;
using Answer = std::function<JsonLine(std::istream&)>;

telemetry::CivilTime readTime(std::istream& in) {
  telemetry::CivilTime time{};
  in >> time.year >> time.month >> time.day >> time.hour >> time.minute >> time.second;
  return time;
}

JsonLine answerTimestamp(std::istream& in) {
  std::int64_t epoch = 0;
  in >> epoch;
  return JsonLine().text("timestamp", telemetry::timestamp(epoch));
}

JsonLine answerEpoch(std::istream& in) {
  return JsonLine().number("epoch", telemetry::epochFromMalaysianTime(readTime(in)));
}

JsonLine answerValid(std::istream& in) {
  return JsonLine().flag("valid", telemetry::isValid(readTime(in)));
}

const std::map<std::string, Answer> answers{
    {"timestamp", answerTimestamp},
    {"epoch", answerEpoch},
    {"valid", answerValid},
};

}

int main() {
  std::string line;
  while (std::getline(std::cin, line)) {
    std::istringstream in(line);
    std::string question;
    in >> question;
    const auto answer = answers.find(question);
    if (answer == answers.end()) {
      std::cerr << "unknown question: " << line << "\n";
      return 2;
    }
    answer->second(in).print(std::cout);
  }
  return 0;
}
