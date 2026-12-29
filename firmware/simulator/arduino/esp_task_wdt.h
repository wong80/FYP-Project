#pragma once

#include <cstdint>

int esp_task_wdt_init(std::uint32_t seconds, bool panic);
int esp_task_wdt_add(void* task);
int esp_task_wdt_reset();
