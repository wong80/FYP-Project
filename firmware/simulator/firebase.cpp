#include "firebase.h"

#include <optional>

namespace simulator {

namespace {

constexpr milliseconds tokenLifetime{3'600'000};
const std::string signInUrl =
    "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=";
const std::string readingsUrl = databaseUrl + "/UsersData/" + userId + "/readings/";

std::optional<std::string> between(const std::string& text, const std::string& before,
                                   const std::string& after) {
  const std::size_t start = text.find(before);
  if (start == std::string::npos) return std::nullopt;
  const std::size_t from = start + before.size();
  const std::size_t end = after.empty() ? text.size() : text.find(after, from);
  if (end == std::string::npos) return std::nullopt;
  return text.substr(from, end - from);
}

telemetry::HttpResponse refusal(int status, const std::string& message) {
  return {status, R"({"error": {"code": )" + std::to_string(status) + R"(, "message": ")" +
                      message + R"("}})"};
}

telemetry::HttpResponse signIn(World& world, const telemetry::HttpRequest& request) {
  if (request.url != signInUrl + apiKey) return refusal(400, "API key not valid");
  const bool knownUser = request.body.find("\"email\":\"" + email + "\"") != std::string::npos;
  if (!knownUser || world.server.refusesPassword) return refusal(400, "INVALID_LOGIN_CREDENTIALS");
  const std::string token = "token-" + std::to_string(++world.server.tokensIssued);
  world.server.tokenExpiry[token] = world.now() + tokenLifetime;
  return {200, R"({"kind": "identitytoolkit#VerifyPasswordResponse", "localId": ")" + userId +
                   R"(", "email": ")" + email + R"(", "idToken": ")" + token +
                   R"(", "registered": true, "expiresIn": "3600"})"};
}

bool isAuthorised(const World& world, const std::string& url) {
  const auto token = between(url, "auth=", "&");
  if (!token) return false;
  const auto expiry = world.server.tokenExpiry.find(*token);
  return expiry != world.server.tokenExpiry.end() && world.now() < expiry->second;
}

telemetry::HttpResponse store(World& world, const telemetry::HttpRequest& request) {
  const auto key = between(request.url, readingsUrl, ".json");
  if (!key) return {404, R"({"error": "404 Not Found"})"};
  if (!isAuthorised(world, request.url)) return {401, R"({"error": "Auth token is expired"})"};
  const auto previous = world.server.database.find(*key);
  const bool lost = previous != world.server.database.end() && previous->second != request.body;
  world.server.database[*key] = request.body;
  world.report("stored", [&](JsonLine& line) {
    line.text("key", *key).text("value", request.body).flag("overwrote", lost);
  });
  return {request.url.find("print=silent") == std::string::npos ? 200 : 204, ""};
}

}

telemetry::HttpResponse answerAsFirebase(World& world, const telemetry::HttpRequest& request) {
  if (world.server.status) return {*world.server.status, "unavailable"};
  if (request.method == "POST") return signIn(world, request);
  if (request.method == "PUT") return store(world, request);
  return {405, ""};
}

}
