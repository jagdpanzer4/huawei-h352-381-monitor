import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from huawei_monitor.db import Database
from huawei_monitor.models import IncidentRecord, ModemSnapshot, ProbeCheck, SampleRecord
from huawei_monitor.traffic import TrafficDay


@pytest.fixture
async def database(tmp_path):
    db = Database(tmp_path / "monitor.db", retention_days=90)
    await db.initialize()
    yield db


@pytest.mark.asyncio
async def test_daily_traffic_is_persisted_once_and_retains_partial_flags(database: Database) -> None:
    first = TrafficDay(download_bytes=100, upload_bytes=20, download_partial=True)
    await database.save_daily_traffic("2026-11-25", first)
    await database.save_daily_traffic("2026-11-25", TrafficDay(download_bytes=999, upload_bytes=999))
    records = await database.get_daily_traffic("2026-11-01", "2026-11-30")
    assert records == [{
        "day": "2026-11-25", "download_bytes": 100, "upload_bytes": 20,
        "download_partial": True, "upload_partial": False,
    }]


@pytest.mark.asyncio
async def test_device_information_tracks_changes_until_acknowledged_and_limits_snapshots(
    database: Database,
) -> None:
    now = datetime.now(UTC)
    await database.save_device_information(now, {"DeviceName": "H352", "SoftwareVersion": "1"})
    assert (await database.get_device_information())["changed"] == []

    await database.save_device_information(
        now + timedelta(hours=1), {"DeviceName": None, "SoftwareVersion": "2"}
    )
    info = await database.get_device_information()
    assert info["values"] == {"DeviceName": "H352", "SoftwareVersion": "2"}
    assert info["changed"] == ["SoftwareVersion"]

    await database.save_device_information(
        now + timedelta(days=1, seconds=1), {"SoftwareVersion": "2"}
    )
    with sqlite3.connect(database.path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM device_information_snapshots").fetchone()[0] == 2
    assert (await database.get_device_information())["changed"] == ["SoftwareVersion"]
    await database.acknowledge_device_information(
        (await database.get_device_information())["revision"]
    )
    assert (await database.get_device_information())["changed"] == []


def test_modem_snapshot_requires_timezone_aware_timestamp() -> None:
    with pytest.raises(ValidationError):
        ModemSnapshot(timestamp=datetime(2026, 1, 1), metrics={})

    snapshot = ModemSnapshot(
        timestamp=datetime(2026, 1, 1, tzinfo=UTC),
        metrics={"rssi": -80, "available": None},
    )
    assert snapshot.timestamp.tzinfo == UTC


def test_database_rejects_in_memory_path() -> None:
    with pytest.raises(ValueError, match="persistent file path"):
        Database(":memory:")


@pytest.mark.asyncio
async def test_initialize_migrates_existing_probe_history_without_losing_rows(tmp_path) -> None:
    path = tmp_path / "legacy.db"
    timestamp = datetime.now(UTC)
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE probe_checks (id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, "
            "name TEXT NOT NULL, success INTEGER NOT NULL, error TEXT)"
        )
        connection.execute(
            "INSERT INTO probe_checks (timestamp, name, success) VALUES (?, ?, ?)",
            (timestamp.isoformat(), "legacy.example", 1),
        )
    database = Database(path)
    await database.initialize()
    await database.initialize()
    results = await database.query_probes(
        timestamp - timedelta(seconds=1), timestamp + timedelta(seconds=1), 10, 0,
    )
    assert len(results) == 1
    assert results[0].name == "legacy.example"
    assert results[0].probe_name is None


@pytest.mark.asyncio
async def test_round_trips_samples_and_independent_probe_checks(
    database: Database, sample_record: SampleRecord, probe_check: ProbeCheck
) -> None:
    await database.save_sample(sample_record)
    await database.save_probe(probe_check)

    samples = await database.query_samples(
        sample_record.timestamp - timedelta(seconds=1),
        sample_record.timestamp + timedelta(seconds=1),
        limit=10,
        offset=0,
    )
    probes = await database.query_probes(
        probe_check.timestamp - timedelta(seconds=1),
        probe_check.timestamp + timedelta(seconds=1),
        limit=10,
        offset=0,
    )

    assert samples == [sample_record]
    assert probes == [probe_check]


@pytest.mark.asyncio
async def test_probe_errors_are_sanitized_before_persistence(database: Database) -> None:
    timestamp = datetime.now(UTC)
    sensitive_error = (
        "ConnectError: https://alice:pass-123@probe.example/check"
        "?token=query-token-456&sig=query-signature-789 response body=detail-abc"
    )
    check = ProbeCheck(
        timestamp=timestamp,
        name="credentialed-probe",
        success=False,
        error=sensitive_error,
    )
    assert check.error == "probe failed"
    check = check.model_copy(update={"error": sensitive_error})

    await database.save_probe(check)
    probes = await database.query_probes(
        timestamp - timedelta(seconds=1),
        timestamp + timedelta(seconds=1),
        limit=10,
        offset=0,
    )

    with sqlite3.connect(database.path) as connection:
        persisted_error = connection.execute(
            "SELECT error FROM probe_checks WHERE name = ?",
            ("credentialed-probe",),
        ).fetchone()[0]

    assert probes[0].error == "probe failed"
    assert persisted_error == "probe failed"
    assert not any(
        sensitive in persisted_error
        for sensitive in (
            "alice",
            "pass-123",
            "query-token-456",
            "query-signature-789",
            "detail-abc",
        )
    )


@pytest.mark.asyncio
async def test_sample_read_errors_are_sanitized_before_persistence(database: Database) -> None:
    timestamp = datetime.now(UTC)
    sample = SampleRecord(
        timestamp=timestamp,
        metrics={},
        read_errors={
            "device.signal": "timeout at http://admin:secret@router/private",
            "device.information": "not supported",
        },
        modem_reachable=False,
    )

    await database.save_sample(sample)
    samples = await database.query_samples(
        timestamp - timedelta(seconds=1),
        timestamp + timedelta(seconds=1),
        limit=10,
        offset=0,
    )

    assert samples[0].read_errors == {
        "device.signal": "probe failed",
        "device.information": "not supported",
    }


@pytest.mark.asyncio
async def test_persists_incident_recovery_time(database: Database, incident_record: IncidentRecord) -> None:
    incident_id = await database.open_incident(incident_record)
    recovered_at = incident_record.started_at + timedelta(minutes=3)

    await database.close_incident(incident_id, recovered_at)
    incidents = await database.query_incidents(
        incident_record.started_at - timedelta(seconds=1),
        recovered_at + timedelta(seconds=1),
        limit=10,
        offset=0,
    )

    assert len(incidents) == 1
    assert incidents[0].id == incident_id
    assert incidents[0].recovered_at == recovered_at


@pytest.mark.asyncio
async def test_get_open_incident_returns_only_an_unrecovered_incident(
    database: Database, incident_record: IncidentRecord
) -> None:
    incident_id = await database.open_incident(incident_record)

    opened = await database.get_open_incident()
    assert opened is not None
    assert opened.id == incident_id
    assert opened.started_at == incident_record.started_at
    assert opened.recovered_at is None

    await database.close_incident(incident_id, incident_record.started_at + timedelta(minutes=1))
    assert await database.get_open_incident() is None


@pytest.mark.asyncio
async def test_queries_apply_pagination_and_validate_bounds(
    database: Database, sample_record: SampleRecord
) -> None:
    for offset_seconds in range(3):
        await database.save_sample(
            sample_record.model_copy(
                update={
                    "timestamp": sample_record.timestamp + timedelta(seconds=offset_seconds)
                }
            )
        )
    start = sample_record.timestamp - timedelta(seconds=1)
    end = sample_record.timestamp + timedelta(seconds=5)

    page = await database.query_samples(start, end, limit=1, offset=1)

    assert len(page) == 1
    assert page[0].timestamp == sample_record.timestamp + timedelta(seconds=1)
    with pytest.raises(ValueError):
        await database.query_samples(start, end, limit=1001, offset=0)
    with pytest.raises(ValueError):
        await database.query_samples(start, end, limit=10, offset=-1)


@pytest.mark.asyncio
async def test_summary_counts_records_in_range(
    database: Database,
    sample_record: SampleRecord,
    probe_check: ProbeCheck,
    incident_record: IncidentRecord,
) -> None:
    await database.save_sample(sample_record)
    await database.save_probe(probe_check)
    await database.open_incident(incident_record)
    start = min(sample_record.timestamp, probe_check.timestamp, incident_record.started_at)
    end = max(sample_record.timestamp, probe_check.timestamp, incident_record.started_at) + timedelta(
        seconds=1
    )

    summary = await database.query_summary(start, end)

    assert summary == {
        "sample_count": 1,
        "probe_count": 1,
        "incident_count": 1,
        "open_incident_count": 1,
    }


@pytest.mark.asyncio
async def test_pruning_removes_old_records_but_keeps_open_incidents(database: Database) -> None:
    now = datetime.now(UTC).replace(microsecond=0)
    old = now - timedelta(days=100)
    cutoff = now - timedelta(days=90)
    await database.save_sample(
        SampleRecord(timestamp=old, metrics={"rssi": -80}, modem_reachable=True)
    )
    await database.save_probe(
        ProbeCheck(timestamp=old, name="old", success=False, error="timeout")
    )
    completed_id = await database.open_incident(
        IncidentRecord(
            started_at=old,
            recovered_at=old + timedelta(minutes=1),
            incident_type="internet",
        )
    )
    open_id = await database.open_incident(
        IncidentRecord(started_at=old, incident_type="modem")
    )

    assert await database.query_samples(old, now + timedelta(seconds=1), 10, 0) == []
    assert await database.query_probes(old, now + timedelta(seconds=1), 10, 0) == []

    deleted = await database.prune_before(cutoff)

    assert deleted == {"samples": 1, "probes": 1, "incidents": 1}
    assert await database.query_samples(old, now + timedelta(seconds=1), 10, 0) == []
    assert await database.query_probes(old, now + timedelta(seconds=1), 10, 0) == []
    incidents = await database.query_incidents(old, now + timedelta(seconds=1), 10, 0)
    assert [incident.id for incident in incidents] == [open_id]
    assert completed_id != open_id
