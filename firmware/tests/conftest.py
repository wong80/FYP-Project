import pytest

from firmware.tests.host_build import compile_cpp, probe_sources
from firmware.tests.probe import Probe


@pytest.fixture(scope="session")
def probe(tmp_path_factory: pytest.TempPathFactory) -> Probe:
    folder = tmp_path_factory.mktemp("host tools")
    return Probe(compile_cpp(probe_sources(), folder / "probe"))
