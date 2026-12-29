#pragma once

#include <sys/time.h>

using sntp_sync_time_cb_t = void (*)(timeval*);

void sntp_set_time_sync_notification_cb(sntp_sync_time_cb_t callback);
