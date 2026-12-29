#include <array>
#include <cstdlib>
#include <functional>
#include <iostream>
#include <map>
#include <sstream>
#include <string>

#include "json_line.h"
#include "telemetry/civil_time.h"
#include "telemetry/json.h"
#include "telemetry/reading_format.h"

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

telemetry::Moment readMoment(std::istream& in) {
  std::string epoch;
  long long uptime = 0;
  in >> epoch >> uptime;
  telemetry::Moment moment{std::nullopt, std::chrono::seconds(uptime)};
  if (epoch != "-") moment.epoch = std::stoll(epoch);
  return moment;
}

telemetry::Phases readPhases(std::istream& in) {
  telemetry::Phases phases;
  std::array<std::string, 3> words;
  for (std::size_t index = 0; in >> words[0] >> words[1] >> words[2]; ++index) {
    phases.at(index) = telemetry::measurementFrom({std::strtof(words[0].c_str(), nullptr),
                                                   std::strtof(words[1].c_str(), nullptr),
                                                   std::strtof(words[2].c_str(), nullptr)});
  }
  return phases;
}

JsonLine answerReading(std::istream& in) {
  const telemetry::Moment moment = readMoment(in);
  const telemetry::Phases phases = readPhases(in);
  return JsonLine()
      .text("row", telemetry::readingRow(moment, phases))
      .text("json", telemetry::readingJson(moment.epoch.value_or(0), phases));
}

std::string readHex(std::istream& in) {
  std::string text;
  std::string digits;
  in >> digits;
  for (std::size_t index = 1; index + 1 < digits.size(); index += 2) {
    text += static_cast<char>(std::stoi(digits.substr(index, 2), nullptr, 16));
  }
  return text;
}

JsonLine answerEvent(std::istream& in) {
  const telemetry::Moment moment = readMoment(in);
  const std::string event = readHex(in);
  return JsonLine().text("row", telemetry::eventRow(moment, event, readHex(in)));
}

JsonLine answerJsonText(std::istream& in) {
  return JsonLine().text("json", telemetry::jsonText(readHex(in)));
}

JsonLine answerFindText(std::istream& in) {
  const std::string name = readHex(in);
  const auto found = telemetry::findJsonText(readHex(in), name);
  return JsonLine().flag("found", found.has_value()).text("text", found.value_or(""));
}

JsonLine answerHeaders(std::istream&) {
  return JsonLine()
      .text("readings", telemetry::readingsHeader)
      .text("events", telemetry::eventsHeader);
}

const std::map<std::string, Answer> answers{
    {"timestamp", answerTimestamp}, {"epoch", answerEpoch},     {"valid", answerValid},
    {"reading", answerReading},     {"event", answerEvent},     {"json_text", answerJsonText},
    {"find_text", answerFindText},  {"headers", answerHeaders},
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
