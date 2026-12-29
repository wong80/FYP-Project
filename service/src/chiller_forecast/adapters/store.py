import json
import math
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

import pandas as pd
import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from chiller_forecast.domain.clock import LOCAL_ZONE
from chiller_forecast.domain.columns import INDEX, READING_COLUMNS

COLUMNS = sql.SQL(", ").join(map(sql.Identifier, READING_COLUMNS))
SHOWN_ROLES = ["champion", "fallback"]


class Store:
    def __init__(self, connection: psycopg.Connection) -> None:
        self._connection = connection

    def lock(self, name: str) -> None:
        self._connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (name,))

    def clock(self) -> pd.Timestamp:
        return _local(self._value("SELECT now()"))

    def readings(
        self,
        source: str,
        start: pd.Timestamp | None = None,
        end: pd.Timestamp | None = None,
        *,
        as_of: pd.Timestamp | None = None,
    ) -> pd.DataFrame:
        query = sql.SQL(
            "SELECT ts, {columns} FROM readings WHERE source = %(source)s "
            "AND (%(start)s::timestamptz IS NULL OR ts >= %(start)s) "
            "AND (%(end)s::timestamptz IS NULL OR ts < %(end)s) "
            "AND (%(as_of)s::timestamptz IS NULL OR ingested_at <= %(as_of)s) ORDER BY ts"
        ).format(columns=COLUMNS)
        moments = {"start": start, "end": end, "as_of": as_of}
        parameters = {name: _aware(moment) for name, moment in moments.items()}
        rows = self._connection.execute(query, {"source": source, **parameters}).fetchall()
        return _readings([row[0] for row in rows], [row[1:] for row in rows])

    def newest_reading(self, source: str) -> pd.Timestamp | None:
        newest = self._value("SELECT max(ts) FROM readings WHERE source = %s", source)
        return None if newest is None else _local(newest)

    def add_readings(self, source: str, readings: pd.DataFrame) -> int:
        return self._insert("readings", list(READING_COLUMNS), source, "ts", _records(readings))

    def rejected(
        self, source: str, start: pd.Timestamp, end: pd.Timestamp, *, unreviewed_only: bool = False
    ) -> pd.DataFrame:
        rows = self._connection.execute(
            "SELECT ts, payload FROM quarantine WHERE source = %s AND ts >= %s AND ts < %s "
            "AND NOT (reviewed AND %s) ORDER BY ts, id",
            (source, _aware(start), _aware(end), unreviewed_only),
        ).fetchall()
        values = [[payload.get(name) for name in READING_COLUMNS] for _, payload in rows]
        return _readings([at for at, _ in rows], values)

    def add_rejected(self, source: str, quarantine: pd.DataFrame, run: int) -> int:
        records = [
            (at, {"reason": values.pop("reason"), "payload": values, "ingest_run": run})
            for at, values in _records(quarantine)
        ]
        return self._insert(
            "quarantine", ["reason", "payload", "ingest_run"], source, "ts", records
        )

    def add_flags(self, source: str, flags: pd.DataFrame, run: int) -> int:
        records = [
            (at, {"check_name": check, "detail": detail, "ingest_run": run})
            for at, check, detail in zip(flags[INDEX], flags["check"], flags["detail"], strict=True)
        ]
        columns = ["check_name", "detail", "ingest_run"]
        return self._insert("data_flags", columns, source, "ts", records)

    def start_run(self, source: str) -> int:
        run: int = self._value("INSERT INTO ingest_runs (source) VALUES (%s) RETURNING id", source)
        return run

    def finish_run(
        self, run: int, status: str, counts: Mapping[str, int], message: str | None = None
    ) -> None:
        names = ("rows_received", "rows_new", "rows_clean", "rows_quarantined", "gap_hours")
        self._connection.execute(
            "UPDATE ingest_runs SET finished_at = clock_timestamp(), status = %s, message = %s, "
            "rows_received = %s, rows_new = %s, rows_clean = %s, rows_quarantined = %s, "
            "gap_hours = %s WHERE id = %s",
            (status, message, *(counts.get(name) for name in names), run),
        )

    def has_forecast(self, source: str, target: pd.Timestamp) -> bool:
        found: bool = self._value(
            "SELECT EXISTS (SELECT FROM forecasts "
            "WHERE source = %s AND target_ts = %s AND role = ANY(%s))",
            source,
            _aware(target),
            SHOWN_ROLES,
        )
        return found

    def add_forecasts(self, source: str, forecasts: pd.DataFrame) -> int:
        columns = ["role", "model_version", "predicted_kw", "delay_hours", "reason"]
        delay = forecasts["delay_hours"].astype("Int64")
        records = _records(forecasts[columns].assign(delay_hours=delay))
        return self._insert("forecasts", columns, source, "target_ts", records)

    def replace_replay(
        self, source: str, start: pd.Timestamp, end: pd.Timestamp, forecasts: pd.DataFrame
    ) -> int:
        self._connection.execute(
            "DELETE FROM forecasts WHERE source = %s AND role = 'replay' "
            "AND target_ts >= %s AND target_ts < %s",
            (source, _aware(start), _aware(end)),
        )
        return self.add_forecasts(source, forecasts)

    def record_event(
        self, event: str, model: str, version: str | None, detail: Mapping[str, Any]
    ) -> None:
        self._connection.execute(
            "INSERT INTO model_events (event, model_name, model_version, detail) "
            "VALUES (%s, %s, %s, %s::jsonb)",
            (event, model, version, json.dumps(_plain(detail))),
        )

    def recent_events(self, limit: int) -> list[dict[str, Any]]:
        return self._rows(
            "SELECT created_at, event, model_version, detail FROM model_events "
            "ORDER BY id DESC LIMIT %s",
            limit,
        )

    def latest_runs(self) -> list[dict[str, Any]]:
        return self._rows(
            "SELECT DISTINCT ON (source) source, started_at, status, rows_received, rows_new, "
            "rows_clean, rows_quarantined, gap_hours, message FROM ingest_runs "
            "ORDER BY source, id DESC"
        )

    def newest_readings(self) -> list[dict[str, Any]]:
        return self._rows(
            "SELECT source, max(ts) AS newest, count(*) AS hours FROM readings "
            "GROUP BY source ORDER BY source"
        )

    def latest_forecast(self) -> dict[str, Any] | None:
        rows = self._rows(
            "SELECT source, target_ts, role, model_version, predicted_kw, delay_hours, reason "
            "FROM forecasts WHERE role = ANY(%s) ORDER BY target_ts DESC LIMIT 1",
            SHOWN_ROLES,
        )
        return rows[0] if rows else None

    def _value(self, query: str, *parameters: Any) -> Any:
        row = self._connection.execute(query.encode(), parameters).fetchone()
        return None if row is None else row[0]

    def _rows(self, query: str, *parameters: Any) -> list[dict[str, Any]]:
        with self._connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(query.encode(), parameters).fetchall()
        return [
            {
                name: _local(value) if isinstance(value, datetime) else value
                for name, value in row.items()
            }
            for row in rows
        ]

    def _insert(
        self,
        table: str,
        columns: list[str],
        source: str,
        time_column: str,
        records: Sequence[tuple[pd.Timestamp, Mapping[str, Any]]],
    ) -> int:
        if not records:
            return 0
        documents = [
            _plain({"source": source, time_column: _aware(at), **values}) for at, values in records
        ]
        names = sql.SQL(", ").join(map(sql.Identifier, ["source", time_column, *columns]))
        statement = sql.SQL(
            "INSERT INTO {table} ({names}) SELECT {names} "
            "FROM jsonb_populate_recordset(NULL::{table}, %s::jsonb) ON CONFLICT DO NOTHING"
        ).format(table=sql.Identifier(table), names=names)
        return self._connection.execute(statement, (json.dumps(documents),)).rowcount


def _readings(times: list[datetime], values: list[Any]) -> pd.DataFrame:
    index = pd.DatetimeIndex([_local(at) for at in times], name=INDEX)
    return pd.DataFrame(values, index=index, columns=list(READING_COLUMNS), dtype=float)


def _records(frame: pd.DataFrame) -> list[tuple[pd.Timestamp, dict[str, Any]]]:
    return [
        (at, {str(name): value for name, value in row.items()})
        for at, row in zip(frame.index, frame.to_dict("records"), strict=True)
    ]


def _aware(moment: pd.Timestamp | None) -> datetime | None:
    return None if moment is None else moment.to_pydatetime().replace(tzinfo=LOCAL_ZONE)


def _local(moment: datetime) -> pd.Timestamp:
    return pd.Timestamp(moment.astimezone(LOCAL_ZONE).replace(tzinfo=None))


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(name): _plain(item) for name, item in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if value is pd.NA or (isinstance(value, float) and not math.isfinite(value)):
        return None
    return value.item() if hasattr(value, "item") else value
