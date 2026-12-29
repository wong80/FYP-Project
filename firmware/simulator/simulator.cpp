#include <exception>
#include <iostream>
#include <string>

#include "device.h"
#include "script.h"
#include "world.h"

namespace {

constexpr simulator::milliseconds pauseBetweenPasses{100};

void run(simulator::World& world) {
  std::string reason = "power_on";
  while (true) {
    try {
      world.boot(reason);
      simulator::Device device(world);
      device.start(reason);
      while (true) {
        device.pass();
        world.spend(pauseBetweenPasses);
      }
    } catch (const simulator::Reboot& reboot) {
      reason = reboot.reason;
      world.reportCard();
    }
  }
}

}

int main(int argumentCount, char** arguments) {
  if (argumentCount != 2) {
    std::cerr << "usage: simulator <card folder> < script\n";
    return 2;
  }
  std::ios::sync_with_stdio(false);
  try {
    simulator::World world(simulator::readScript(std::cin), arguments[1], std::cout);
    try {
      run(world);
    } catch (const simulator::EndOfScript&) {
      world.reportCard();
    }
  } catch (const std::exception& error) {
    std::cerr << error.what() << "\n";
    return 2;
  }
  return 0;
}
