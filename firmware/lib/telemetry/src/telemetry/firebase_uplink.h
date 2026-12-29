#pragma once

#include <cstdint>
#include <optional>
#include <string>

#include "telemetry/measurement.h"
#include "telemetry/ports.h"

namespace telemetry {

struct FirebaseAccount {
  std::string apiKey;
  std::string databaseUrl;
  std::string email;
  std::string password;
};

struct Reading {
  std::int64_t epoch;
  Phases phases;
};

enum class UploadStep { signedIn, stored, failed, refused };

class FirebaseUplink {
 public:
  FirebaseUplink(HttpClient& http, FirebaseAccount account);

  UploadStep advance(const Reading& reading, Uptime now);
  void rest() { http_.close(); }
  const std::string& problem() const { return problem_; }

 private:
  struct Session {
    std::string token;
    std::string userId;
    Uptime renewAt;
  };

  UploadStep signIn(Uptime now);
  UploadStep store(const Reading& reading);

  HttpClient& http_;
  FirebaseAccount account_;
  std::optional<Session> session_;
  std::string problem_;
};

}
