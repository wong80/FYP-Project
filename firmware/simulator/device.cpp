#include "device.h"

#include <array>
#include <cstdio>
#include <fstream>
#include <vector>

#include "firebase.h"

namespace simulator {

namespace {

const std::string logPath = "/log.csv";

std::string twoDecimals(float value) {
  std::array<char, 32> text{};
  std::snprintf(text.data(), text.size(), "%.2f", static_cast<double>(value));
  return text.data();
}

std::string threePhaseTime(const telemetry::CivilTime& time) {
  return std::to_string(time.day) + "/" + std::to_string(time.month) + "/" +
         std::to_string(time.year) + " " + std::to_string(time.hour) + ":" +
         std::to_string(time.minute) + ":" + std::to_string(time.second);
}

std::string singlePhaseTime(const telemetry::CivilTime& time) {
  return telemetry::timestamp(telemetry::epochFromMalaysianTime(time)).substr(0, 19);
}

}

Device::Device(World& world)
    : world_(world),
      rtc_(world),
      meters_(world),
      card_(world),
      wifi_(world),
      http_(world),
      screen_(world) {}

std::string Device::signIn() {
  const auto response = http_.send(
      {"POST",
       "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=" + apiKey,
       "{\"email\":\"" + email + "\"}"});
  const std::size_t token = response.body.find("token-");
  if (token == std::string::npos) return "";
  return response.body.substr(token, response.body.find('"', token) - token);
}

void Device::start(const std::string&) {
  wifi_.join(telemetry::WifiNetwork::eduroam);
  while (!wifi_.connected()) world_.spend(milliseconds{1'000});
  while (token_.empty()) {
    token_ = signIn();
    world_.spend(milliseconds{1'000});
  }
  while (!rtc_.read()) world_.spend(milliseconds{1'000});
  world_.spend(milliseconds{2'000});
  if (!card_.mount()) return;
  const bool threePhase = meters_.count() == 3;
  if (!threePhase && card_.end(logPath) != telemetry::FileEnd::empty) return;
  std::ofstream log(world_.cardFolder / logPath.substr(1), std::ios::binary | std::ios::trunc);
  log << ", , , ,\r\n"
      << (threePhase ? "ID,TimeStamp,Voltage1,Current1,Power1,Voltage2,Current2,Power2,"
                       "Voltage3,Current3,Power3\r\n"
                     : "ID,TimeStamp,Current,Voltage,Power\r\n");
}

void Device::pass() {
  const auto now = rtc_.read();
  const bool threePhase = meters_.count() == 3;
  const std::string time =
      threePhase ? threePhaseTime(now->malaysianTime) : singlePhaseTime(now->malaysianTime);
  std::string row = std::to_string(id_++) + "," + time;
  std::string value = "{\"timestamp\":\"" + time + "\"";
  telemetry::ScreenPage page;
  for (std::size_t index = 0; index < meters_.count(); ++index) {
    const auto [volts, amps, watts] = meters_.read(index);
    const std::string phase = threePhase ? std::to_string(index + 1) : "";
    row += "," + twoDecimals(volts) + "," + twoDecimals(amps) + "," + twoDecimals(watts);
    value += ",\"voltage" + phase + "\":\"" + twoDecimals(volts) + "\",\"current" + phase +
             "\":\"" + twoDecimals(amps) + "\",\"power" + phase + "\":\"" + twoDecimals(watts) +
             "\"";
    page.large.at(index) = std::to_string(index + 1) + ": " + twoDecimals(volts) + "V";
  }
  screen_.show(page);
  card_.append(logPath, row + "\r\n");
  if (firebaseId_ % 50 == 49) token_ = signIn();
  http_.send({"PUT",
              databaseUrl + "/UsersData/" + userId + "/readings/" + std::to_string(firebaseId_++) +
                  ".json?auth=" + token_ + "&print=silent",
              value + "}"});
  world_.spend(milliseconds{60'000});
}

}
