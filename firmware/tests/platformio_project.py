import configparser
import os
import re
from collections.abc import Iterable
from pathlib import Path

from firmware.tests.host_build import FIRMWARE

SOURCES = FIRMWARE / "src"


def read_configuration() -> configparser.ConfigParser:
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(FIRMWARE / "platformio.ini", encoding="utf-8")
    return parser


CONFIGURATION = read_configuration()
ENVIRONMENTS = [
    section.removeprefix("env:") for section in CONFIGURATION if section.startswith("env:")
]


def option(environment: str, name: str) -> str:
    shared = CONFIGURATION["env"]
    text = CONFIGURATION[f"env:{environment}"].get(name, shared.get(name, ""))
    return re.sub(r"\$\{env\.(\w+)\}", lambda reference: shared[reference[1]], text)


def definitions(environment: str) -> list[str]:
    flags = option(environment, "build_flags") + " " + option(environment, "build_src_flags")
    return [flag for flag in flags.split() if flag.startswith("-D")]


def selected(pattern: str) -> Iterable[Path]:
    for path in SOURCES.glob(pattern.rstrip("/")):
        yield from path.rglob("*.cpp") if path.is_dir() else [path]


def sources(environment: str) -> list[Path]:
    chosen: set[Path] = set()
    for action, pattern in re.findall(r"([+-])<([^>]+)>", option(environment, "build_src_filter")):
        change = chosen.update if action == "+" else chosen.difference_update
        change(selected(pattern))
    return sorted(chosen, key=os.fspath)
