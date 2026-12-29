#include "telemetry/firebase_uplink.h"

#include <string_view>
#include <utility>

#include "telemetry/json.h"
#include "telemetry/reading_format.h"

namespace telemetry {

namespace {

using namespace std::chrono_literals;

constexpr Uptime sessionLength = 50min;
constexpr std::string_view signInUrl =
    "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=";
constexpr std::string_view secureScheme = "https://";

std::string withSchemeOnly(std::string_view url) {
  const std::size_t scheme = url.find("://");
  if (scheme != std::string_view::npos) url.remove_prefix(scheme + 3);
  while (!url.empty() && url.back() == '/') url.remove_suffix(1);
  return std::string(secureScheme).append(url);
}

std::string describe(std::string_view step, int status) {
  return std::string(step) + ' ' + (status > 0 ? std::to_string(status) : "no answer");
}

}

FirebaseUplink::FirebaseUplink(HttpClient& http, FirebaseAccount account)
    : http_(http), account_(std::move(account)) {
  account_.databaseUrl = withSchemeOnly(account_.databaseUrl);
}

UploadStep FirebaseUplink::advance(const Reading& reading, Uptime now) {
  const bool sessionIsUsable = session_ && now < session_->renewAt;
  return sessionIsUsable ? store(reading) : signIn(now);
}

UploadStep FirebaseUplink::signIn(Uptime now) {
  session_.reset();
  const HttpResponse response = http_.send({"POST", std::string(signInUrl) + account_.apiKey,
                                            "{\"email\":" + jsonText(account_.email) +
                                                ",\"password\":" + jsonText(account_.password) +
                                                ",\"returnSecureToken\":true}"});
  const auto token = findJsonText(response.body, "idToken");
  const auto userId = findJsonText(response.body, "localId");
  if (response.status == 200 && token && userId) {
    session_ = Session{*token, *userId, now + sessionLength};
    return UploadStep::signedIn;
  }
  problem_ = describe("sign-in", response.status);
  if (const auto message = findJsonText(response.body, "message")) problem_ += ' ' + *message;
  const bool isRefused = response.status >= 400 && response.status < 500;
  return isRefused ? UploadStep::refused : UploadStep::failed;
}

UploadStep FirebaseUplink::store(const Reading& reading) {
  const HttpResponse response = http_.send(
      {"PUT",
       account_.databaseUrl + "/UsersData/" + session_->userId + "/readings/" +
           std::to_string(reading.epoch) + ".json?auth=" + session_->token + "&print=silent",
       readingJson(reading.epoch, reading.phases)});
  if (response.status == 200 || response.status == 204) return UploadStep::stored;
  if (response.status == 401) session_.reset();
  problem_ = describe("reading", response.status);
  return UploadStep::failed;
}

}
