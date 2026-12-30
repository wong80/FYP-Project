import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from importlib import resources

import psycopg

from chiller_forecast.adapters.store import Store

MIGRATION_LOCK = "chiller-forecast migrations"


@dataclass(frozen=True)
class Migration:
    name: str
    statements: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.statements.encode()).hexdigest()


class ChangedMigrationError(RuntimeError):
    pass


def migrations() -> list[Migration]:
    folder = resources.files("chiller_forecast.adapters").joinpath("migrations")
    scripts = sorted(
        (entry for entry in folder.iterdir() if entry.name.endswith(".sql")),
        key=lambda entry: entry.name,
    )
    return [
        Migration(script.name.removesuffix(".sql"), script.read_text(encoding="utf-8"))
        for script in scripts
    ]


class Database:
    def __init__(self, url: str) -> None:
        self.url = url

    @contextmanager
    def begin(self) -> Iterator[Store]:
        with psycopg.connect(self.url) as connection:
            yield Store(connection)

    def migrate(self) -> list[str]:
        with psycopg.connect(self.url) as connection:
            Store(connection).lock(MIGRATION_LOCK)
            connection.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "name text PRIMARY KEY, checksum text NOT NULL, "
                "applied_at timestamptz NOT NULL DEFAULT now())"
            )
            rows = connection.execute("SELECT name, checksum FROM schema_migrations").fetchall()
            done: dict[str, str] = dict(rows)
            return [
                migration.name
                for migration in migrations()
                if _apply(connection, migration, done.get(migration.name))
            ]


def _apply(connection: psycopg.Connection, migration: Migration, applied: str | None) -> bool:
    if applied == migration.checksum:
        return False
    if applied is not None:
        raise ChangedMigrationError(
            f"{migration.name} was edited after it was applied; add a new migration instead"
        )
    connection.execute(migration.statements.encode())
    connection.execute(
        "INSERT INTO schema_migrations (name, checksum) VALUES (%s, %s)",
        (migration.name, migration.checksum),
    )
    return True
