import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import AsyncIterator

import aiosqlite

from huawei_monitor.models import (
    IncidentRecord,
    ProbeCheck,
    SampleRecord,
    sanitize_probe_error,
)


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    return value.astimezone(UTC).isoformat()


def _datetime(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(UTC)


class Database:
    def __init__(self, path: str | Path, retention_days: int = 90) -> None:
        if retention_days <= 0:
            raise ValueError("retention_days must be positive")
        self.path = Path(path)
        if str(self.path) == ":memory:":
            raise ValueError("Database requires a persistent file path; ':memory:' is unsupported")
        self.retention_days = retention_days

    @asynccontextmanager
    async def _connect(self) -> AsyncIterator[aiosqlite.Connection]:
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = aiosqlite.connect(self.path)
        async with connection:
            connection.row_factory = aiosqlite.Row
            yield connection

    async def initialize(self) -> None:
        async with self._connect() as connection:
            await connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS samples (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    metrics_json TEXT NOT NULL,
                    read_errors_json TEXT NOT NULL,
                    modem_reachable INTEGER NOT NULL CHECK (modem_reachable IN (0, 1))
                );
                CREATE INDEX IF NOT EXISTS samples_timestamp_idx
                    ON samples(timestamp, id);

                CREATE TABLE IF NOT EXISTS probe_checks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    name TEXT NOT NULL,
                    probe_name TEXT,
                    success INTEGER NOT NULL CHECK (success IN (0, 1)),
                    error TEXT
                );
                CREATE INDEX IF NOT EXISTS probe_checks_timestamp_idx
                    ON probe_checks(timestamp, id);

                CREATE TABLE IF NOT EXISTS incidents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at TEXT NOT NULL,
                    recovered_at TEXT,
                    incident_type TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS incidents_started_at_idx
                    ON incidents(started_at, id);
                """
            )
            cursor = await connection.execute("PRAGMA table_info(probe_checks)")
            if "probe_name" not in {row["name"] for row in await cursor.fetchall()}:
                await connection.execute("ALTER TABLE probe_checks ADD COLUMN probe_name TEXT")
            await connection.commit()

    async def save_sample(self, sample: SampleRecord) -> None:
        read_errors = {
            key: "not supported" if error == "not supported" else "probe failed"
            for key, error in sample.read_errors.items()
            if error
        }
        async with self._connect() as connection:
            await connection.execute(
                """
                INSERT INTO samples (timestamp, metrics_json, read_errors_json, modem_reachable)
                VALUES (?, ?, ?, ?)
                """,
                (
                    _timestamp(sample.timestamp),
                    json.dumps(sample.metrics, allow_nan=False),
                    json.dumps(read_errors, allow_nan=False),
                    int(sample.modem_reachable),
                ),
            )
            await connection.commit()

    async def save_probe(self, check: ProbeCheck) -> None:
        async with self._connect() as connection:
            await connection.execute(
                """
                INSERT INTO probe_checks (timestamp, name, probe_name, success, error)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    _timestamp(check.timestamp),
                    check.name,
                    check.probe_name,
                    int(check.success),
                    sanitize_probe_error(check.error),
                ),
            )
            await connection.commit()

    async def open_incident(self, incident: IncidentRecord) -> int:
        async with self._connect() as connection:
            cursor = await connection.execute(
                """
                INSERT INTO incidents (started_at, recovered_at, incident_type)
                VALUES (?, ?, ?)
                """,
                (
                    _timestamp(incident.started_at),
                    _timestamp(incident.recovered_at) if incident.recovered_at else None,
                    incident.incident_type,
                ),
            )
            await connection.commit()
            return int(cursor.lastrowid)

    async def get_open_incident(
        self, incident_type: str = "internet"
    ) -> IncidentRecord | None:
        async with self._connect() as connection:
            cursor = await connection.execute(
                """
                SELECT id, started_at, recovered_at, incident_type
                FROM incidents
                WHERE incident_type = ? AND recovered_at IS NULL
                ORDER BY started_at, id
                LIMIT 1
                """,
                (incident_type,),
            )
            row = await cursor.fetchone()
        if row is None:
            return None
        return IncidentRecord(
            id=row["id"],
            started_at=_datetime(row["started_at"]),
            recovered_at=None,
            incident_type=row["incident_type"],
        )

    async def close_incident(self, incident_id: int, recovered_at: datetime) -> None:
        async with self._connect() as connection:
            cursor = await connection.execute(
                """
                UPDATE incidents
                SET recovered_at = ?
                WHERE id = ? AND recovered_at IS NULL
                """,
                (_timestamp(recovered_at), incident_id),
            )
            await connection.commit()
            if cursor.rowcount != 1:
                raise ValueError(f"open incident {incident_id} not found")

    async def query_samples(
        self, start: datetime, end: datetime, limit: int, offset: int
    ) -> list[SampleRecord]:
        self._validate_query(start, end, limit, offset)
        retained_start = max(
            _timestamp(start),
            _timestamp(datetime.now(UTC) - timedelta(days=self.retention_days)),
        )
        async with self._connect() as connection:
            cursor = await connection.execute(
                """
                SELECT timestamp, metrics_json, read_errors_json, modem_reachable
                FROM samples
                WHERE timestamp >= ? AND timestamp <= ?
                ORDER BY timestamp, id
                LIMIT ? OFFSET ?
                """,
                (retained_start, _timestamp(end), limit, offset),
            )
            rows = await cursor.fetchall()
        return [
            SampleRecord(
                timestamp=_datetime(row["timestamp"]),
                metrics=json.loads(row["metrics_json"]),
                read_errors=json.loads(row["read_errors_json"]),
                modem_reachable=bool(row["modem_reachable"]),
            )
            for row in rows
        ]

    async def get_latest_sample(self) -> SampleRecord | None:
        retained_start = _timestamp(
            datetime.now(UTC) - timedelta(days=self.retention_days)
        )
        async with self._connect() as connection:
            cursor = await connection.execute(
                """
                SELECT timestamp, metrics_json, read_errors_json, modem_reachable
                FROM samples
                WHERE timestamp >= ?
                ORDER BY timestamp DESC, id DESC
                LIMIT 1
                """,
                (retained_start,),
            )
            row = await cursor.fetchone()
        if row is None:
            return None
        return SampleRecord(
            timestamp=_datetime(row["timestamp"]),
            metrics=json.loads(row["metrics_json"]),
            read_errors=json.loads(row["read_errors_json"]),
            modem_reachable=bool(row["modem_reachable"]),
        )

    async def get_latest_probes(self) -> list[ProbeCheck]:
        retained_start = _timestamp(
            datetime.now(UTC) - timedelta(days=self.retention_days)
        )
        async with self._connect() as connection:
            cursor = await connection.execute(
                """
                SELECT timestamp, name, probe_name, success, error
                FROM probe_checks
                WHERE timestamp >= ? AND timestamp = (
                    SELECT timestamp
                    FROM probe_checks
                    WHERE timestamp >= ?
                    ORDER BY timestamp DESC, id DESC
                    LIMIT 1
                )
                ORDER BY id DESC
                """,
                (retained_start, retained_start),
            )
            rows = await cursor.fetchall()
        return [
            ProbeCheck(
                timestamp=_datetime(row["timestamp"]),
                name=row["name"],
                probe_name=row["probe_name"],
                success=bool(row["success"]),
                error=row["error"],
            )
            for row in rows
        ]

    async def query_probes(
        self, start: datetime, end: datetime, limit: int, offset: int
    ) -> list[ProbeCheck]:
        self._validate_query(start, end, limit, offset)
        retained_start = max(
            _timestamp(start),
            _timestamp(datetime.now(UTC) - timedelta(days=self.retention_days)),
        )
        async with self._connect() as connection:
            cursor = await connection.execute(
                """
                SELECT timestamp, name, probe_name, success, error
                FROM probe_checks
                WHERE timestamp >= ? AND timestamp <= ?
                ORDER BY timestamp, id
                LIMIT ? OFFSET ?
                """,
                (retained_start, _timestamp(end), limit, offset),
            )
            rows = await cursor.fetchall()
        return [
            ProbeCheck(
                timestamp=_datetime(row["timestamp"]),
                name=row["name"],
                probe_name=row["probe_name"],
                success=bool(row["success"]),
                error=row["error"],
            )
            for row in rows
        ]

    async def query_incidents(
        self, start: datetime, end: datetime, limit: int, offset: int
    ) -> list[IncidentRecord]:
        self._validate_query(start, end, limit, offset)
        async with self._connect() as connection:
            cursor = await connection.execute(
                """
                SELECT id, started_at, recovered_at, incident_type
                FROM incidents
                WHERE started_at <= ? AND (recovered_at IS NULL OR recovered_at >= ?)
                ORDER BY started_at, id
                LIMIT ? OFFSET ?
                """,
                (_timestamp(end), _timestamp(start), limit, offset),
            )
            rows = await cursor.fetchall()
        return [
            IncidentRecord(
                id=row["id"],
                started_at=_datetime(row["started_at"]),
                recovered_at=_datetime(row["recovered_at"]) if row["recovered_at"] else None,
                incident_type=row["incident_type"],
            )
            for row in rows
        ]

    async def query_summary(self, start: datetime, end: datetime) -> dict[str, int]:
        self._validate_range(start, end)
        start_value, end_value = _timestamp(start), _timestamp(end)
        async with self._connect() as connection:
            sample_cursor = await connection.execute(
                "SELECT COUNT(*) FROM samples WHERE timestamp >= ? AND timestamp <= ?",
                (start_value, end_value),
            )
            probe_cursor = await connection.execute(
                "SELECT COUNT(*) FROM probe_checks WHERE timestamp >= ? AND timestamp <= ?",
                (start_value, end_value),
            )
            incident_cursor = await connection.execute(
                """
                SELECT COUNT(*), SUM(CASE WHEN recovered_at IS NULL THEN 1 ELSE 0 END)
                FROM incidents
                WHERE started_at <= ? AND (recovered_at IS NULL OR recovered_at >= ?)
                """,
                (end_value, start_value),
            )
            sample_count = (await sample_cursor.fetchone())[0]
            probe_count = (await probe_cursor.fetchone())[0]
            incident_count, open_count = await incident_cursor.fetchone()
        return {
            "sample_count": sample_count,
            "probe_count": probe_count,
            "incident_count": incident_count,
            "open_incident_count": open_count or 0,
        }

    async def prune_before(self, cutoff: datetime) -> dict[str, int]:
        cutoff_value = _timestamp(cutoff)
        async with self._connect() as connection:
            sample_cursor = await connection.execute(
                "DELETE FROM samples WHERE timestamp < ?", (cutoff_value,)
            )
            probe_cursor = await connection.execute(
                "DELETE FROM probe_checks WHERE timestamp < ?", (cutoff_value,)
            )
            incident_cursor = await connection.execute(
                """
                DELETE FROM incidents
                WHERE recovered_at IS NOT NULL AND recovered_at < ?
                """,
                (cutoff_value,),
            )
            await connection.commit()
        return {
            "samples": sample_cursor.rowcount,
            "probes": probe_cursor.rowcount,
            "incidents": incident_cursor.rowcount,
        }

    @staticmethod
    def _validate_range(start: datetime, end: datetime) -> None:
        start_value, end_value = _timestamp(start), _timestamp(end)
        if start_value > end_value:
            raise ValueError("start must be at or before end")

    @classmethod
    def _validate_query(cls, start: datetime, end: datetime, limit: int, offset: int) -> None:
        cls._validate_range(start, end)
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        if offset < 0:
            raise ValueError("offset must be non-negative")
