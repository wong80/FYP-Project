#pragma once

enum esp_log_level_t { ESP_LOG_NONE = 0 };

void esp_log_level_set(const char* tag, esp_log_level_t level);
