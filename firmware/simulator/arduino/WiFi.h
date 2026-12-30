#pragma once

#include "Arduino.h"

enum wl_status_t { WL_IDLE_STATUS = 0, WL_CONNECTED = 3, WL_DISCONNECTED = 6 };
enum wifi_mode_t { WIFI_STA = 1 };
enum wpa2_auth_method_t { WPA2_AUTH_PEAP = 1 };

class WiFiClass {
 public:
  void persistent(bool enabled);
  bool mode(wifi_mode_t mode);
  bool setAutoReconnect(bool enabled);
  wl_status_t begin(const char* name, wpa2_auth_method_t method, const char* identity,
                    const char* username, const char* password);
  wl_status_t begin(const char* name, const char* password);
  bool disconnect(bool wifiOff = false, bool erase = false);
  bool isConnected();
};

extern WiFiClass WiFi;
