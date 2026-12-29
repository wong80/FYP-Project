import re
import tomllib

import pytest

from firmware.tests import platformio_project
from firmware.tests.host_build import FIRMWARE

EXACT_VERSION = re.compile(
    r"[\w-]+/[\w .-]+@\d+\.\d+\.\d+|https://\S+/refs/tags/v?\d+\.\d+\.\d+\.zip"
)
DEVICES = ["three_phase", "single_phase"]
CHECKS = {
    "check_screen_clock": "screen_clock.cpp",
    "check_sd_card": "sd_card.cpp",
    "check_meters": "meters.cpp",
}


def test_there_is_one_project_with_the_three_phase_device_as_default() -> None:
    projects = [path for path in FIRMWARE.rglob("platformio.ini") if ".pio" not in path.parts]
    assert projects == [FIRMWARE / "platformio.ini"]
    assert platformio_project.CONFIGURATION["platformio"]["default_envs"] == "three_phase"
    assert sorted(platformio_project.ENVIRONMENTS) == sorted([*DEVICES, *CHECKS])


@pytest.mark.parametrize("environment", platformio_project.ENVIRONMENTS)
def test_platform_and_libraries_have_exact_versions(environment: str) -> None:
    platform = platformio_project.option(environment, "platform")
    assert re.fullmatch(r"espressif32@\d+\.\d+\.\d+", platform)
    libraries = platformio_project.option(environment, "lib_deps").strip().splitlines()
    assert libraries
    assert [library for library in libraries if not EXACT_VERSION.fullmatch(library)] == []


def test_the_build_command_pins_platformio_itself() -> None:
    settings = tomllib.loads((FIRMWARE.parent / "pyproject.toml").read_text(encoding="utf-8"))
    command = settings["tool"]["poe"]["tasks"]["firmware-build"]["cmd"]
    assert re.search(r"\bplatformio@\d+\.\d+\.\d+\b", command)


@pytest.mark.parametrize("environment", DEVICES)
def test_a_device_contains_no_check_sketch(environment: str) -> None:
    folders = {path.parent.name for path in platformio_project.sources(environment)}
    assert folders == {"src", "drivers"}


@pytest.mark.parametrize(("environment", "sketch"), CHECKS.items())
def test_a_check_contains_one_sketch_and_only_the_drivers_it_uses(
    environment: str, sketch: str
) -> None:
    files = platformio_project.sources(environment)
    assert [path.name for path in files if path.parent.name == "bringup"] == [sketch]
    assert {path.parent.name for path in files} == {"bringup", "drivers"}


def test_every_source_file_belongs_to_an_environment() -> None:
    used = {
        path
        for environment in platformio_project.ENVIRONMENTS
        for path in platformio_project.sources(environment)
    }
    assert used == set(platformio_project.SOURCES.rglob("*.cpp"))


def test_secrets_are_read_in_one_place() -> None:
    folders = [platformio_project.SOURCES, FIRMWARE / "lib"]
    files = [path for folder in folders for path in folder.rglob("*") if path.is_file()]
    readers = [path.name for path in files if '"secrets.h"' in path.read_text(encoding="utf-8")]
    assert readers == ["credentials.cpp"]


def test_pins_are_numbered_in_one_place() -> None:
    numbered = re.compile(r"\b(METER\d_[RT]X_PIN|\w+_PIN)\s+\d+")
    files = [path for path in platformio_project.SOURCES.rglob("*") if path.is_file()]
    assert [path for path in files if numbered.search(path.read_text(encoding="utf-8"))] == []


def test_credentials_never_meet_the_arduino_headers() -> None:
    text = (platformio_project.SOURCES / "credentials.cpp").read_text(encoding="utf-8")
    included = re.findall(r'#include [<"](.+?)[>"]', text)
    assert not {"Arduino.h", "WiFi.h"} & set(included)
    assert included.index("credentials.h") < included.index("secrets.h")
