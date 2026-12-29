import pytest

from firmware.tests.device import BoardBuilder
from firmware.tests.host_build import compile_cpp, probe_sources, simulator_sources
from firmware.tests.probe import Probe
from firmware.tests.simulation import Simulator


@pytest.fixture(scope="session")
def probe(tmp_path_factory: pytest.TempPathFactory) -> Probe:
    folder = tmp_path_factory.mktemp("host tools")
    return Probe(compile_cpp(probe_sources(), folder / "probe"))


@pytest.fixture(scope="session")
def simulator(tmp_path_factory: pytest.TempPathFactory) -> Simulator:
    folder = tmp_path_factory.mktemp("host tools")
    program = compile_cpp(simulator_sources(), folder / "simulator")
    return Simulator(program, folder)


@pytest.fixture(scope="session")
def boards(tmp_path_factory: pytest.TempPathFactory) -> BoardBuilder:
    return BoardBuilder(tmp_path_factory.mktemp("host tools"))
