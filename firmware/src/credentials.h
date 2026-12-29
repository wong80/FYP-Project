#pragma once

#include <optional>
#include <string>

#include "telemetry/firebase_uplink.h"

struct EnterpriseLogin {
  std::string network;
  std::string identity;
  std::string username;
  std::string password;
  std::string certificate;
};

struct PersonalLogin {
  std::string network;
  std::string password;
};

struct Credentials {
  std::optional<EnterpriseLogin> eduroam;
  std::optional<PersonalLogin> privateNetwork;
  std::optional<telemetry::FirebaseAccount> firebase;
};

Credentials readCredentials();
