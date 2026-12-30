#include <array>
#include <cstdlib>
#include <functional>
#include <iostream>
#include <map>
#include <sstream>
#include <string>

#include "json_line.h"
#include "telemetry/bounded_queue.h"
#include "telemetry/civil_time.h"
#include "telemetry/clock_registers.h"
#include "telemetry/json.h"
#include "telemetry/minute_schedule.h"
#include "telemetry/queued_reading.h"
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

JsonLine answerClockRegisters(std::istream& in) {
  std::ostringstream hex;
  for (const int content : telemetry::registersFor(readTime(in))) {
    hex << (hex.tellp() > 0 ? " " : "") << std::hex << content / 16 << content % 16;
  }
  return JsonLine().text("registers", hex.str());
}

JsonLine answerClockTime(std::istream& in) {
  telemetry::ClockRegisters registers{};
  for (auto& content : registers) {
    int value = 0;
    in >> std::hex >> value;
    content = static_cast<std::uint8_t>(value);
  }
  const telemetry::CivilTime time = telemetry::timeFrom(registers);
  std::ostringstream fields;
  fields << time.year << ' ' << time.month << ' ' << time.day << ' ' << time.hour << ' '
         << time.minute << ' ' << time.second;
  return JsonLine().text("time", fields.str()).flag("valid", telemetry::isValid(time));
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

JsonLine answerSchedule(std::istream& in) {
  telemetry::MinuteSchedule schedule;
  std::vector<std::int64_t> due;
  while (in >> std::ws && !in.eof()) due.push_back(schedule.isDue(readMoment(in)) ? 1 : 0);
  return JsonLine().numbers("due", due);
}

JsonLine answerQueuedReading(std::istream& in) {
  const telemetry::Moment moment = readMoment(in);
  const telemetry::Phases phases = readPhases(in);
  const telemetry::Reading reading{*moment.epoch, phases};
  const telemetry::Reading restored = telemetry::QueuedReading(reading).reading();
  return JsonLine()
      .text("before", telemetry::readingJson(reading.epoch, reading.phases))
      .text("after", telemetry::readingJson(restored.epoch, restored.phases))
      .number("bytes", sizeof(telemetry::QueuedReading));
}

JsonLine answerQueue(std::istream& in) {
  telemetry::BoundedQueue<std::int64_t, 5> queue;
  std::vector<std::int64_t> taken;
  std::int64_t lost = 0;
  for (std::string word; in >> word;) {
    if (word != "take") {
      if (!queue.push(std::stoll(word))) ++lost;
    } else if (!queue.empty()) {
      taken.push_back(queue.front());
      queue.pop();
    }
  }
  std::vector<std::int64_t> waiting;
  for (; !queue.empty(); queue.pop()) waiting.push_back(queue.front());
  return JsonLine().numbers("taken", taken).numbers("waiting", waiting).number("lost", lost);
}

std::map<std::string, Answer> knownAnswers() {
  return {
      {"timestamp", answerTimestamp},
      {"epoch", answerEpoch},
      {"valid", answerValid},
      {"clock_registers", answerClockRegisters},
      {"clock_time", answerClockTime},
      {"reading", answerReading},
      {"event", answerEvent},
      {"json_text", answerJsonText},
      {"find_text", answerFindText},
      {"headers", answerHeaders},
      {"schedule", answerSchedule},
      {"queue", answerQueue},
      {"queued_reading", answerQueuedReading},
  };
}

}

int main() {
  const std::map<std::string, Answer> answers = knownAnswers();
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
