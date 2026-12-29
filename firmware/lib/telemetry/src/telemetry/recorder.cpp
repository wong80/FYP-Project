#include "telemetry/recorder.h"

#include <utility>

#include "telemetry/status_page.h"

namespace telemetry {

namespace {

using namespace std::chrono_literals;

constexpr LogFile readingsFile{"/readings.csv", readingsHeader};
constexpr LogFile eventsFile{"/events.csv", eventsHeader};
constexpr std::int64_t secondsForUploads = 20;
constexpr Uptime pauseAfterFailure = 45s;
constexpr Uptime pauseAfterRefusal = 15min;
constexpr Uptime timeBetweenScreenUpdates = 1s;
constexpr Uptime timeBetweenScreenSearches = 60s;
constexpr int failuresBeforeChangingNetwork = 10;

std::optional<FirebaseUplink> uplinkFor(HttpClient& http, const Settings& settings) {
  if (!settings.account) return std::nullopt;
  return FirebaseUplink(http, *settings.account);
}

}

Recorder::Recorder(const Hardware& hardware, const Settings& settings)
    : hardware_(hardware),
      timekeeper_(hardware.rtc, hardware.networkTime),
      network_(hardware.wifi, settings.networks),
      card_(hardware.card),
      uplink_(uplinkFor(hardware.http, settings)) {
  meterAnswers_.fill(true);
}

void Recorder::start(std::string_view resetReason) {
  hardware_.watchdog.feed();
  const Uptime now = hardware_.clock.now();
  note("boot", std::string(resetReason));
  timekeeper_.update(now, notices_);
  if (!card_.mountWhenDue(now)) noteCard(false);
  keepNotices(momentAt(now));
  writeEvents();
  latest_ = readMeters();
  refreshScreen(momentAt(now), now);
}

void Recorder::pass() {
  hardware_.watchdog.feed();
  const Uptime now = hardware_.clock.now();
  timekeeper_.update(now, notices_);
  network_.update(now, notices_);
  const Moment moment = momentAt(now);
  if (schedule_.isDue(moment)) {
    recordReading(moment, now);
  } else {
    card_.mountWhenDue(now);
    uploadNextReading(moment, now);
  }
  keepNotices(moment);
  writeEvents();
  refreshScreen(moment, now);
}

Moment Recorder::momentAt(Uptime now) const {
  return {timekeeper_.epochAt(now), std::chrono::duration_cast<std::chrono::seconds>(now)};
}

Phases Recorder::readMeters() {
  Phases phases;
  for (std::size_t index = 0; index < hardware_.meters.count(); ++index) {
    phases.at(index) = measurementFrom(hardware_.meters.read(index));
  }
  return phases;
}

void Recorder::recordReading(const Moment& moment, Uptime now) {
  latest_ = readMeters();
  noteMeters(latest_);
  const std::string row = readingRow(moment, latest_);
  print(row);
  const bool logged = card_.append(readingsFile, row) ||
                      (card_.mount(now) && card_.append(readingsFile, row));
  if (!logged) ++readingsMissing_;
  noteCard(logged);
  if (moment.epoch && uplink_ && !waiting_.push(QueuedReading({*moment.epoch, latest_}))) {
    if (readingsDropped_++ == 0) note("queue_full", "");
  }
  shown_.reset();
}

void Recorder::uploadNextReading(const Moment& moment, Uptime now) {
  const bool isEarlyInTheMinute = moment.epoch && *moment.epoch % 60 < secondsForUploads;
  const bool canUpload = uplink_ && network_.current() && !waiting_.empty();
  if (!canUpload || !isEarlyInTheMinute || now < nextUpload_) return;
  settleUpload(uplink_->advance(waiting_.front().reading(), now), now);
}

void Recorder::settleUpload(UploadStep step, Uptime now) {
  switch (step) {
    case UploadStep::signedIn:
      return;
    case UploadStep::stored:
      waiting_.pop();
      noteUpload(true);
      if (waiting_.empty()) uplink_->rest();
      return;
    case UploadStep::failed:
      nextUpload_ = now + pauseAfterFailure;
      noteUpload(false);
      if (++failuresInARow_ >= failuresBeforeChangingNetwork) {
        failuresInARow_ = 0;
        network_.tryNextNetwork(now, notices_);
      }
      return;
    case UploadStep::refused:
      nextUpload_ = now + pauseAfterRefusal;
      noteUpload(false);
      return;
  }
}

void Recorder::noteUpload(bool works) {
  if (!works) uplink_->rest();
  if (works) failuresInARow_ = 0;
  if (std::exchange(uploadWorks_, works) != works) {
    note(works ? "upload_recovered" : "upload_failed", works ? "" : uplink_->problem());
  }
  if (works && readingsDropped_ > 0) {
    note("readings_dropped", std::to_string(std::exchange(readingsDropped_, 0)));
  }
}

void Recorder::noteCard(bool works) {
  if (std::exchange(cardWorks_, works) == works) return;
  note(works ? "card_recovered" : "card_failed",
       works ? std::to_string(std::exchange(readingsMissing_, 0)) + " readings missing" : "");
}

void Recorder::noteMeters(const Phases& phases) {
  for (std::size_t index = 0; index < hardware_.meters.count(); ++index) {
    const bool answers = phases[index].has_value();
    if (std::exchange(meterAnswers_[index], answers) == answers) continue;
    note(answers ? "meter_answering" : "meter_silent", std::to_string(index + 1));
  }
}

void Recorder::note(std::string event, std::string detail) {
  notices_.push_back({std::move(event), std::move(detail)});
}

void Recorder::keepNotices(const Moment& moment) {
  for (const Notice& notice : std::exchange(notices_, {})) {
    print(eventRow(moment, notice.event, notice.detail));
    if (!events_.push({moment, notice})) ++eventsDropped_;
  }
}

void Recorder::writeEvents() {
  while (!events_.empty()) {
    const Event& event = events_.front();
    if (!card_.append(eventsFile,
                      eventRow(event.moment, event.notice.event, event.notice.detail))) {
      noteCard(false);
      return;
    }
    events_.pop();
    noteCard(true);
  }
  if (eventsDropped_ > 0) {
    note("events_dropped", std::to_string(std::exchange(eventsDropped_, 0)));
  }
}

void Recorder::print(std::string_view line) {
  if (!hardware_.meters.occupyConsolePort()) hardware_.console.print(line);
}

void Recorder::refreshScreen(const Moment& moment, Uptime now) {
  if (now < nextScreenUpdate_) return;
  const ScreenPage page =
      statusPage({hardware_.meters.count(), latest_, moment.epoch, network_.current(), cardWorks_,
                  uplink_ ? std::optional(waiting_.size()) : std::nullopt});
  const bool isVisible = shown_ == page || hardware_.screen.show(page);
  shown_ = isVisible ? std::optional(page) : std::nullopt;
  nextScreenUpdate_ = now + (isVisible ? timeBetweenScreenUpdates : timeBetweenScreenSearches);
}

}
