#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "telemetry/bounded_queue.h"
#include "telemetry/card_log.h"
#include "telemetry/firebase_uplink.h"
#include "telemetry/measurement.h"
#include "telemetry/minute_schedule.h"
#include "telemetry/network_supervisor.h"
#include "telemetry/notice.h"
#include "telemetry/ports.h"
#include "telemetry/queued_reading.h"
#include "telemetry/reading_format.h"
#include "telemetry/timekeeper.h"

namespace telemetry {

struct Hardware {
  SteadyClock& clock;
  RealTimeClock& rtc;
  NetworkTime& networkTime;
  Meters& meters;
  LogStore& card;
  WifiRadio& wifi;
  HttpClient& http;
  Screen& screen;
  Watchdog& watchdog;
  Console& console;
};

struct Settings {
  std::vector<WifiNetwork> networks;
  std::optional<FirebaseAccount> account;
};

class Recorder {
 public:
  Recorder(const Hardware& hardware, const Settings& settings);

  void start(std::string_view resetReason);
  void pass();

 private:
  struct Event {
    Moment moment;
    Notice notice;
  };

  Moment momentAt(Uptime now) const;
  Phases readMeters();
  void recordReading(const Moment& moment, Uptime now);
  void uploadNextReading(const Moment& moment, Uptime now);
  void settleUpload(UploadStep step, Uptime now);
  void noteUpload(bool works);
  void noteCard(bool works);
  void noteMeters(const Phases& phases);
  void note(std::string event, std::string detail);
  void keepNotices(const Moment& moment);
  void writeEvents();
  void print(std::string_view line);
  void refreshScreen(const Moment& moment, Uptime now);

  Hardware hardware_;
  Timekeeper timekeeper_;
  NetworkSupervisor network_;
  CardLog card_;
  std::optional<FirebaseUplink> uplink_;
  MinuteSchedule schedule_;
  BoundedQueue<QueuedReading, 1440> waiting_;
  BoundedQueue<Event, 32> events_;
  Notices notices_;
  Phases latest_{};
  std::array<bool, maxPhases> meterAnswers_{};
  std::optional<ScreenPage> shown_;
  Uptime nextScreenUpdate_{0};
  Uptime nextUpload_{0};
  std::size_t readingsDropped_ = 0;
  std::size_t readingsMissing_ = 0;
  std::size_t eventsDropped_ = 0;
  int failuresInARow_ = 0;
  bool cardWorks_ = true;
  bool uploadWorks_ = true;
};

}
