#include "device.h"

#include "firebase.h"

namespace simulator {

namespace {

telemetry::Settings settingsFrom(const DeviceSetup& setup) {
  telemetry::Settings settings;
  if (setup.eduroamConfigured) settings.networks.push_back(telemetry::WifiNetwork::eduroam);
  if (setup.privateNetworkConfigured) {
    settings.networks.push_back(telemetry::WifiNetwork::privateNetwork);
  }
  if (setup.accountConfigured) {
    settings.account = telemetry::FirebaseAccount{apiKey, setup.databaseUrl, email, password};
  }
  return settings;
}

}

Device::Device(World& world)
    : clock_(world),
      rtc_(world),
      networkTime_(world),
      meters_(world),
      card_(world),
      wifi_(world),
      http_(world),
      screen_(world),
      watchdog_(world),
      console_(world),
      recorder_(
          {clock_, rtc_, networkTime_, meters_, card_, wifi_, http_, screen_, watchdog_, console_},
          settingsFrom(world.setup)) {}

}
