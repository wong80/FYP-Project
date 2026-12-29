#include "drivers/https_client.h"

#include <cstdint>
#include <string>

extern const std::uint8_t trustedRoots[] asm("_binary_x509_crt_bundle_start");

namespace {

constexpr std::int32_t connectMilliseconds = 5000;
constexpr std::uint16_t replyMilliseconds = 5000;
constexpr unsigned long handshakeSeconds = 10;

}

HttpsClient::HttpsClient() {
  connection_.setCACertBundle(trustedRoots);
  connection_.setHandshakeTimeout(handshakeSeconds);
  http_.setReuse(true);
  http_.setConnectTimeout(connectMilliseconds);
  http_.setTimeout(replyMilliseconds);
}

telemetry::HttpResponse HttpsClient::send(const telemetry::HttpRequest& request) {
  if (!http_.begin(connection_, request.url.c_str())) return {0, ""};
  http_.addHeader("Content-Type", "application/json");
  std::string body = request.body;
  const int status = http_.sendRequest(request.method.c_str(),
                                       reinterpret_cast<std::uint8_t*>(body.data()), body.size());
  telemetry::HttpResponse response{status > 0 ? status : 0, ""};
  if (status > 0 && status != HTTP_CODE_NO_CONTENT) response.body = http_.getString().c_str();
  http_.end();
  return response;
}

void HttpsClient::close() { connection_.stop(); }
