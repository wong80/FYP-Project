#include "world.h"

#include <fstream>
#include <iterator>
#include <set>
#include <stdexcept>
#include <utility>

namespace simulator {

namespace {

using Words = std::vector<std::string>;
using Command = std::function<void(World&, const Words&)>;

constexpr std::int64_t defaultStartEpoch = 1'798'696'770;

bool isUp(const std::string& word) {
  if (word == "up" || word == "present") return true;
  if (word == "down" || word == "missing") return false;
  throw std::invalid_argument("expected up, down, present or missing: " + word);
}

std::int64_t secondsIn(const std::string& duration) {
  return std::chrono::duration_cast<std::chrono::seconds>(parseDuration(duration)).count();
}

void changeDevice(World& world, const Words& words) {
  world.setup.phases = words.at(1) == "single_phase" ? 1 : 3;
}

void changeSecrets(World& world, const Words& words) {
  const bool configured = words.at(2) == "configured";
  if (words.at(1) == "eduroam") world.setup.eduroamConfigured = configured;
  if (words.at(1) == "private") world.setup.privateNetworkConfigured = configured;
  if (words.at(1) == "account") world.setup.accountConfigured = configured;
  if (words.at(1) == "database_url") world.setup.databaseUrl = words.at(2);
}

void changeWifi(World& world, const Words& words) {
  if (words.at(2) == "leads_nowhere") {
    world.network.eduroamLeadsNowhere = true;
    return;
  }
  if (words.at(1) != "private") world.network.eduroam = isUp(words.back());
  if (words.at(1) != "eduroam") world.network.privateNetwork = isUp(words.back());
  if (!world.connected()) world.network.joined.reset();
}

void changeInternet(World& world, const Words& words) {
  world.network.internet = isUp(words.at(1));
}

void changeTimeServer(World& world, const Words& words) {
  world.network.timeServer = isUp(words.at(1));
}

void changeServer(World& world, const Words& words) {
  const std::string& behaviour = words.at(1);
  if (behaviour == "recovers") {
    world.server.status.reset();
    world.server.silent = false;
    world.server.refusesPassword = false;
  } else if (behaviour == "answers") {
    world.server.status = std::stoi(words.at(2));
  } else if (behaviour == "silent") {
    world.server.silent = true;
  } else if (behaviour == "refuses_password") {
    world.server.refusesPassword = true;
  } else if (behaviour == "loses_replies") {
    world.server.repliesToLose = std::stoi(words.at(2));
  } else if (behaviour == "delays") {
    world.server.delay = parseDuration(words.at(2));
  } else if (behaviour == "forgets_tokens") {
    world.server.tokenExpiry.clear();
  } else {
    throw std::invalid_argument("server " + behaviour);
  }
}

void changeCard(World& world, const Words& words) {
  const std::string& state = words.at(1);
  if (state == "tears") {
    world.card.tearsAfter = std::stoul(words.at(2));
  } else if (state == "full") {
    world.card.full = true;
  } else if (state == "emptied") {
    world.card.full = false;
  } else {
    world.card.present = isUp(state);
    if (!world.card.present) world.card.mounted = false;
  }
}

void changeRtc(World& world, const Words& words) {
  const std::string& state = words.at(1);
  if (state == "lost_power") {
    world.rtc.lostPower = true;
  } else if (state == "garbled") {
    world.rtc.garbled = true;
  } else if (state == "clear") {
    world.rtc.garbled = false;
  } else if (state == "fast") {
    world.rtc.fastBySeconds = secondsIn(words.at(2));
  } else if (state == "slow") {
    world.rtc.fastBySeconds = -secondsIn(words.at(2));
  } else if (state == "misread") {
    world.rtc.nextAnswerWrongBySeconds = secondsIn(words.at(2));
  } else {
    world.rtc.present = isUp(state);
  }
}

void changeMeter(World& world, const Words& words) {
  SimulatedMeter& meter = world.meters.at(std::stoul(words.at(1)) - 1);
  const std::string& state = words.at(2);
  if (state == "silent") {
    meter.silent = true;
  } else if (state == "hangs") {
    meter.hang = parseDuration(words.at(3));
  } else if (state == "answers") {
    meter.silent = false;
    if (words.size() == 6) {
      meter.values = {std::stof(words.at(3)), std::stof(words.at(4)), std::stof(words.at(5))};
    }
  } else {
    throw std::invalid_argument("meter " + state);
  }
}

void changeScreen(World& world, const Words& words) { world.screenPresent = isUp(words.at(1)); }

void changeCrystal(World& world, const Words& words) {
  world.crystalPartsPerMillion = std::stoll(words.at(1));
}

void restart(World&, const Words& words) { throw Reboot{words.at(1)}; }

void cutPower(World&, const Words& words) { throw Reboot{"power_on", parseDuration(words.at(1))}; }

void finish(World&, const Words&) { throw EndOfScript{}; }

const std::map<std::string, Command>& commands() {
  static const std::map<std::string, Command> all{
      {"device", changeDevice},   {"secrets", changeSecrets},
      {"wifi", changeWifi},       {"internet", changeInternet},
      {"ntp", changeTimeServer},  {"server", changeServer},
      {"card", changeCard},       {"rtc", changeRtc},
      {"meter", changeMeter},     {"screen", changeScreen},
      {"crystal", changeCrystal}, {"reboot", restart},
      {"power_cut", cutPower},    {"end", finish},
  };
  return all;
}

}

World::World(std::vector<Step> steps, std::filesystem::path folder, std::ostream& out)
    : meters{{{{240.1F, 41.235F, 8912.0F}},
              {{239.8F, 43.102F, 9301.1F}},
              {{241.0F, 40.55F, 8795.0F}}}},
      cardFolder(std::move(folder)),
      steps_(std::move(steps)),
      out_(out),
      startEpoch_(defaultStartEpoch) {
  if (!steps_.empty() && steps_.front().words.front() == "start") {
    startEpoch_ = std::stoll(steps_.front().words.at(1));
    nextStep_ = 1;
  }
  applyStepsUntil(milliseconds{0});
}

void World::boot(const Reboot& cause) {
  watchdogDeadline_.reset();
  network.joined.reset();
  card.mounted = false;
  spend(cause.poweredOff);
  bootedAt_ = now_;
  report("boot", [&](JsonLine& line) { line.text("reason", cause.reason); });
}

milliseconds World::uptime() const {
  const milliseconds elapsed = now_ - bootedAt_;
  return elapsed + elapsed * crystalPartsPerMillion / 1'000'000;
}

void World::spend(milliseconds duration) {
  const milliseconds until = now_ + duration;
  applyStepsUntil(until);
  moveTo(until);
}

void World::applyStepsUntil(milliseconds time) {
  while (nextStep_ < steps_.size() && steps_[nextStep_].at <= time) {
    const Step& step = steps_[nextStep_];
    moveTo(step.at);
    ++nextStep_;
    apply(step.words);
  }
}

void World::moveTo(milliseconds time) {
  if (watchdogDeadline_ && time >= *watchdogDeadline_) {
    now_ = *watchdogDeadline_;
    throw Reboot{"task_watchdog"};
  }
  now_ = time;
}

void World::apply(const std::vector<std::string>& words) {
  const auto command = commands().find(words.front());
  if (command == commands().end()) throw std::invalid_argument("command: " + words.front());
  command->second(*this, words);
}

void World::feedWatchdog(milliseconds timeout) { watchdogDeadline_ = now_ + timeout; }

std::int64_t World::trueEpoch() const { return startEpoch_ + now_.count() / 1000; }

bool World::connected() const {
  if (!network.joined || now_ < network.joinedAt) return false;
  return *network.joined == telemetry::WifiNetwork::eduroam ? network.eduroam
                                                            : network.privateNetwork;
}

bool World::online() const {
  const bool stuck =
      network.joined == telemetry::WifiNetwork::eduroam && network.eduroamLeadsNowhere;
  return connected() && network.internet && !stuck;
}

void World::report(const std::string& kind, const std::function<void(JsonLine&)>& describe) {
  JsonLine line;
  line.text("kind", kind).number("at", trueEpoch());
  describe(line);
  line.print(out_);
}

void World::reportCard() {
  if (!std::filesystem::exists(cardFolder)) return;
  std::set<std::filesystem::path> files;
  for (const auto& entry : std::filesystem::directory_iterator(cardFolder)) files.insert(entry);
  for (const auto& path : files) {
    std::ifstream file(path, std::ios::binary);
    const std::string content{std::istreambuf_iterator<char>(file), {}};
    report("file", [&](JsonLine& line) {
      line.text("path", "/" + path.filename().string()).text("content", content);
    });
  }
}

}
