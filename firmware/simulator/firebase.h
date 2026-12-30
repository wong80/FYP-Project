#pragma once

#include "telemetry/ports.h"
#include "world.h"

namespace simulator {

inline constexpr char apiKey[] = "test-api-key";
inline constexpr char email[] = "device@example.com";
inline constexpr char password[] = "quote\" and back\\slash";
inline constexpr char userId[] = "device-uid";

telemetry::HttpResponse answerAsFirebase(World& world, const telemetry::HttpRequest& request);

}
