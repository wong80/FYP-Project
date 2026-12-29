import os
import shutil
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from chiller_forecast.adapters.database import Database
from chiller_forecast.adapters.registry import Registry
from chiller_forecast.config import Settings

MODEL_NAME = "chiller-power"


@pytest.fixture(scope="session")
def server_url() -> Iterator[str]:
    external = os.environ.get("TEST_DATABASE_URL")
    if external:
        yield external
        return
    with (
        TemporaryDirectory(prefix="chiller-postgres-", ignore_cleanup_errors=True) as directory,
        pytest.MonkeyPatch.context() as patch,
    ):
        patch.setenv("XDG_RUNTIME_DIR", directory)
        import pixeltable_pgserver

        server = pixeltable_pgserver.get_server(Path(directory) / "data")
        yield server.get_uri()
        server.cleanup()


@pytest.fixture
def empty_database_url(server_url: str) -> Iterator[str]:
    name = f"test_{uuid4().hex}"
    with psycopg.connect(server_url, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    yield psycopg.conninfo.make_conninfo(server_url, dbname=name)
    with psycopg.connect(server_url, autocommit=True) as connection:
        drop = sql.SQL("DROP DATABASE {} WITH (FORCE)")
        connection.execute(drop.format(sql.Identifier(name)))


@pytest.fixture
def database(empty_database_url: str) -> Database:
    database = Database(empty_database_url)
    database.migrate()
    return database


@pytest.fixture(scope="session")
def registry_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("mlflow") / "template.db"
    assert Registry(f"sqlite:///{path.as_posix()}", MODEL_NAME).champion() is None
    return path


@pytest.fixture
def registry(registry_template: Path, tmp_path: Path) -> Registry:
    path = tmp_path / "mlflow.db"
    shutil.copy(registry_template, path)
    artifacts = (tmp_path / "artifacts").as_uri()
    return Registry(f"sqlite:///{path.as_posix()}", MODEL_NAME, artifact_location=artifacts)


@pytest.fixture
def settings(empty_database_url: str) -> Settings:
    return Settings.from_environment({"DATABASE_URL": empty_database_url})
