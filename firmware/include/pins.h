#pragma once

#ifndef METER3_RX_PIN
#define METER3_RX_PIN 13
#endif

namespace pins {

struct UartPins {
  int receive;
  int transmit;
};

struct I2cPins {
  int data;
  int clock;
};

struct CardPins {
  int clock;
  int miso;
  int mosi;
  int select;
};

constexpr UartPins meter1{33, 32};
constexpr UartPins meter2{26, 25};
constexpr UartPins meter3{METER3_RX_PIN, 12};
constexpr I2cPins i2c{17, 16};
constexpr CardPins card{18, 19, 23, 5};

}
