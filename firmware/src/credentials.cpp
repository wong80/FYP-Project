#include "credentials.h"

#include <string_view>

#if __has_include("secrets.h")
#include "secrets.h"
#else
#include "secrets.example.h"
#endif

#ifndef WIFI_CA_CERTIFICATE
#define WIFI_CA_CERTIFICATE ""
#endif

namespace {

constexpr std::string_view notFilledIn = "REDACTED";

bool isFilledIn(std::string_view value) { return !value.empty() && value != notFilledIn; }

}

Credentials readCredentials() {
  Credentials result;
  if (isFilledIn(EAP_PASSWORD)) {
    result.eduroam =
        EnterpriseLogin{ssid, EAP_IDENTITY, EAP_USERNAME, EAP_PASSWORD, WIFI_CA_CERTIFICATE};
  }
  if (isFilledIn(ssid_private) && password_private != notFilledIn) {
    result.privateNetwork = PersonalLogin{ssid_private, password_private};
  }
  if (isFilledIn(API_KEY) && isFilledIn(USER_PASSWORD)) {
    result.firebase = telemetry::FirebaseAccount{API_KEY, DATABASE_URL, USER_EMAIL, USER_PASSWORD};
  }
  return result;
}
