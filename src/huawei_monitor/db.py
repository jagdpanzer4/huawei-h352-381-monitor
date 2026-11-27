import json
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import AsyncIterator, TypedDict

import aiosqlite

from huawei_monitor.models import (
    IncidentRecord,
    ProbeCheck,
    SampleRecord,
    sanitize_probe_error,
)
from huawei_monitor.traffic import WARSAW, TrafficDay

DeviceValue = str | int | float | bool


class DeviceInformation(TypedDict):
    values: dict[str, DeviceValue]
    changed: list[str]
    read_at: str | None
    revision: int


class DailyTraffic(TypedDict):
    day: str
    download_bytes: int | None
    upload_bytes: int | None
    download_partial: bool
    upload_partial: bool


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

                CREATE TABLE IF NOT EXISTS device_information_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    values_json TEXT NOT NULL,
                    changed_json TEXT NOT NULL,
                    read_at TEXT NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS device_information_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    values_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS daily_traffic (
                    day TEXT PRIMARY KEY,
                    download_bytes INTEGER,
                    upload_bytes INTEGER,
                    download_partial INTEGER NOT NULL,
                    upload_partial INTEGER NOT NULL
                );
                """
            )
            cursor = await connection.execute("PRAGMA table_info(probe_checks)")
            if "probe_name" not in {row["name"] for row in await cursor.fetchall()}:
                await connection.execute("ALTER TABLE probe_checks ADD COLUMN probe_name TEXT")
            cursor = await connection.execute("PRAGMA table_info(device_information_state)")
            if "revision" not in {row["name"] for row in await cursor.fetchall()}:
                await connection.execute(
                    "ALTER TABLE device_information_state ADD COLUMN revision INTEGER NOT NULL DEFAULT 1"
                )
            await connection.commit()

    async def save_device_information(
        self, timestamp: datetime, values: dict[str, DeviceValue | None]
    ) -> None:
        valid = {
            key: value for key, value in values.items()
            if value is not None and (not isinstance(value, str) or value.strip())
        }
        if not valid:
            return
        stamp = _timestamp(timestamp)
        async with self._connect() as connection:
            await connection.execute("BEGIN IMMEDIATE")
            cursor = await connection.execute(
                "SELECT values_json, changed_json FROM device_information_state WHERE id = 1"
            )
            state = await cursor.fetchone()
            previous: dict[str, DeviceValue] = json.loads(state["values_json"]) if state else {}
            changed: set[str] = set(json.loads(state["changed_json"])) if state else set()
            changed.update(key for key, value in valid.items() if key in previous and previous[key] != value)
            previous.update(valid)
            values_json = json.dumps(previous, allow_nan=False)
            await connection.execute(
                """INSERT INTO device_information_state (id, values_json, changed_json, read_at)
                   VALUES (1, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET values_json=excluded.values_json,
                       changed_json=excluded.changed_json, read_at=excluded.read_at,
                       revision=device_information_state.revision + 1""",
                (values_json, json.dumps(sorted(changed)), stamp),
            )
            cursor = await connection.execute(
                "SELECT timestamp FROM device_information_snapshots ORDER BY timestamp DESC, id DESC LIMIT 1"
            )
            latest = await cursor.fetchone()
            if latest is None or timestamp.astimezone(UTC) - _datetime(latest["timestamp"]) >= timedelta(days=1):
                await connection.execute(
                    "INSERT INTO device_information_snapshots (timestamp, values_json) VALUES (?, ?)",
                    (stamp, values_json),
                )
            await connection.commit()

    async def get_device_information(self) -> DeviceInformation:
        async with self._connect() as connection:
            cursor = await connection.execute(
                "SELECT values_json, changed_json, read_at, revision FROM device_information_state WHERE id = 1"
            )
            row = await cursor.fetchone()
        if row is None:
            return {"values": {}, "changed": [], "read_at": None, "revision": 0}
        return {
            "values": json.loads(row["values_json"]),
            "changed": json.loads(row["changed_json"]),
            "read_at": row["read_at"],
            "revision": row["revision"],
        }

    async def acknowledge_device_information(self, revision: int) -> bool:
        async with self._connect() as connection:
            cursor = await connection.execute(
                "UPDATE device_information_state SET changed_json = '[]' WHERE id = 1 AND revision = ?",
                (revision,),
            )
            await connection.commit()
            return cursor.rowcount == 1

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

    async def save_daily_traffic(self, day: str, traffic: TrafficDay) -> None:
        date.fromisoformat(day)
        async with self._connect() as connection:
            await connection.execute(
                """INSERT INTO daily_traffic
                   (day, download_bytes, upload_bytes, download_partial, upload_partial)
                   VALUES (?, ?, ?, ?, ?) ON CONFLICT(day) DO NOTHING""",
                (day, traffic.download_bytes, traffic.upload_bytes,
                 int(traffic.download_partial), int(traffic.upload_partial)),
            )
            await connection.commit()

    async def get_daily_traffic(self, start: str, end: str) -> list[DailyTraffic]:
        date.fromisoformat(start)
        date.fromisoformat(end)
        async with self._connect() as connection:
            cursor = await connection.execute(
                """SELECT day, download_bytes, upload_bytes, download_partial, upload_partial
                   FROM daily_traffic WHERE day >= ? AND day <= ? ORDER BY day""",
                (start, end),
            )
            rows = await cursor.fetchall()
        return [
            {"day": row["day"], "download_bytes": row["download_bytes"],
             "upload_bytes": row["upload_bytes"],
             "download_partial": bool(row["download_partial"]),
             "upload_partial": bool(row["upload_partial"])}
            for row in rows
        ]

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

    async def has_recent_probe_outage(self, interval_seconds: int) -> bool:
        async with self._connect() as connection:
            cursor = await connection.execute(
                """SELECT timestamp, probe_name, success FROM probe_checks
                   WHERE timestamp IN (
                       SELECT DISTINCT timestamp FROM probe_checks
                       ORDER BY timestamp DESC LIMIT 2
                   ) ORDER BY timestamp DESC, id DESC"""
            )
            rows = await cursor.fetchall()
        cycles: dict[str, list[aiosqlite.Row]] = {}
        for row in rows:
            cycles.setdefault(row["timestamp"], []).append(row)
        if len(cycles) != 2:
            return False
        latest, previous = cycles
        now = datetime.now(UTC)
        latest_time, previous_time = _datetime(latest), _datetime(previous)
        if not -timedelta(seconds=interval_seconds) <= now - latest_time <= timedelta(seconds=2 * interval_seconds):
            return False
        if latest_time - previous_time > timedelta(seconds=2 * interval_seconds):
            return False
        return all(
            len(cycle) == 2
            and {row["probe_name"] for row in cycle} == {"probe-1", "probe-2"}
            and not any(row["success"] for row in cycle)
            for cycle in cycles.values()
        )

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

    async def get_incident_contexts(
        self, incidents: list[IncidentRecord], retained_since: datetime
    ) -> list[tuple[list[SampleRecord], list[ProbeCheck]]]:
        contexts: list[tuple[list[SampleRecord], list[ProbeCheck]]] = []
        cutoff = _timestamp(retained_since)
        async with self._connect() as connection:
            for incident in incidents:
                started = _timestamp(incident.started_at)
                cursor = await connection.execute(
                    """
                    SELECT timestamp, metrics_json, read_errors_json, modem_reachable
                    FROM samples
                    WHERE timestamp >= ? AND timestamp < ?
                    ORDER BY timestamp DESC, id DESC LIMIT 3
                    """,
                    (cutoff, started),
                )
                sample_rows = await cursor.fetchall()
                samples = [
                    SampleRecord(
                        timestamp=_datetime(row["timestamp"]),
                        metrics=json.loads(row["metrics_json"]),
                        read_errors=json.loads(row["read_errors_json"]),
                        modem_reachable=bool(row["modem_reachable"]),
                    )
                    for row in reversed(sample_rows)
                ]
                probes: list[ProbeCheck] = []
                if incident.incident_type == "internet" and started >= cutoff:
                    cursor = await connection.execute(
                        """
                        SELECT timestamp, name, probe_name, success, error
                        FROM probe_checks
                        WHERE timestamp = ? AND success = 0
                        ORDER BY id
                        """,
                        (started,),
                    )
                    probes = [
                        ProbeCheck(
                            timestamp=_datetime(row["timestamp"]),
                            name=row["name"],
                            probe_name=row["probe_name"],
                            success=bool(row["success"]),
                            error=row["error"],
                        )
                        for row in await cursor.fetchall()
                    ]
                contexts.append((samples, probes))
        return contexts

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
            await connection.execute(
                "DELETE FROM device_information_snapshots WHERE timestamp < ?", (cutoff_value,)
            )
            await connection.execute(
                "DELETE FROM daily_traffic WHERE day < ?",
                (cutoff.astimezone(WARSAW).date().isoformat(),),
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
