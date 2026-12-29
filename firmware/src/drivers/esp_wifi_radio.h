#pragma once

#include "credentials.h"
#include "telemetry/ports.h"

class EspWifiRadio : public telemetry::WifiRadio {
 public:
  explicit EspWifiRadio(const Credentials& credentials);

  void join(telemetry::WifiNetwork network) override;
  void leave() override;
  bool connected() override;

 private:
  std::optional<EnterpriseLogin> eduroam_;
  std::optional<PersonalLogin> privateNetwork_;
};
