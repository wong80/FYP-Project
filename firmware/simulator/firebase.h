#pragma once

#include <string>

#include "telemetry/ports.h"
#include "world.h"

namespace simulator {

inline const std::string apiKey = "test-api-key";
inline const std::string email = "device@example.com";
inline const std::string password = "quote\" and back\\slash";
inline const std::string databaseUrl = "https://example-meter.firebasedatabase.app";
inline const std::string userId = "device-uid";

telemetry::HttpResponse answerAsFirebase(World& world, const telemetry::HttpRequest& request);

}
