#include "drivers/esp_wifi_radio.h"

#include <WiFi.h>
#include <esp_wpa2.h>

namespace {

void joinWithEnterpriseLogin(const EnterpriseLogin& login) {
  if (!login.certificate.empty()) {
    const auto* text = reinterpret_cast<const unsigned char*>(login.certificate.c_str());
    esp_wifi_sta_wpa2_ent_set_ca_cert(text, static_cast<int>(login.certificate.size() + 1));
  }
  WiFi.begin(login.network.c_str(), WPA2_AUTH_PEAP, login.identity.c_str(), login.username.c_str(),
             login.password.c_str());
}

void joinWithPassword(const PersonalLogin& login) {
  esp_wifi_sta_wpa2_ent_disable();
  WiFi.begin(login.network.c_str(), login.password.empty() ? nullptr : login.password.c_str());
}

}

EspWifiRadio::EspWifiRadio(const Credentials& credentials)
    : eduroam_(credentials.eduroam), privateNetwork_(credentials.privateNetwork) {}

void EspWifiRadio::join(telemetry::WifiNetwork network) {
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(false);
  if (network == telemetry::WifiNetwork::eduroam && eduroam_) joinWithEnterpriseLogin(*eduroam_);
  if (network == telemetry::WifiNetwork::privateNetwork && privateNetwork_) {
    joinWithPassword(*privateNetwork_);
  }
}

void EspWifiRadio::leave() { WiFi.disconnect(); }

bool EspWifiRadio::connected() { return WiFi.isConnected(); }
