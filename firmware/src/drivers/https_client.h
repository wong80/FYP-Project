#pragma once

#include <HTTPClient.h>
#include <WiFiClientSecure.h>

#include "telemetry/ports.h"

class HttpsClient : public telemetry::HttpClient {
 public:
  HttpsClient();

  telemetry::HttpResponse send(const telemetry::HttpRequest& request) override;
  void close() override;

 private:
  WiFiClientSecure connection_;
  HTTPClient http_;
};
