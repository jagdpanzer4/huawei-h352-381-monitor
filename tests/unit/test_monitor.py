import asyncio
import logging
import sqlite3
import threading
import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from requests.exceptions import Timeout

from huawei_monitor.config import Settings
from huawei_monitor.db import Database
from huawei_monitor.models import ModemSnapshot, ProbeCheck, SampleRecord
from huawei_monitor.monitor import Monitor
from huawei_monitor.traffic import WARSAW, day_bounds


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "api_token": "a" * 32,
        "database_path": "unused.db",
        "probe_urls": ("https://one.example/check", "https://two.example/check"),
    }
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
async def database(tmp_path):
    database = Database(tmp_path / "monitor.db", retention_days=30)
    await database.initialize()
    return database


class _Reader:
    def __init__(self, result: ModemSnapshot | Exception) -> None:
        self.result = result

    def read(self) -> ModemSnapshot:
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.mark.asyncio
async def test_poll_finalizes_previous_warsaw_day_once_after_restart(database: Database) -> None:
    today = datetime.now(WARSAW).date()
    previous_day = today - timedelta(days=1)
    start, end = day_bounds(previous_day)
    key = "monitoring.traffic_statistics."
    for timestamp, download, upload in [
        (start + timedelta(seconds=30), 100, 20),
        (start + timedelta(seconds=90), 140, 30),
        (end - timedelta(seconds=30), 160, 35),
    ]:
        await database.save_sample(SampleRecord(
            timestamp=timestamp, modem_reachable=True,
            metrics={key + "TotalDownload": download, key + "TotalUpload": upload},
        ))
    monitor = Monitor(_settings(), database, modem_reader=_Reader(ModemSnapshot(
        timestamp=end + timedelta(seconds=30),
        metrics={key + "TotalDownload": 170, key + "TotalUpload": 40},
    )))
    await monitor.run_modem_poll()
    records = await database.get_daily_traffic(previous_day.isoformat(), previous_day.isoformat())
    assert len(records) == 1
    assert records[0]["download_bytes"] == 60
    assert records[0]["upload_bytes"] == 15
    assert records[0]["download_partial"] is True
    assert records[0]["upload_partial"] is True


@pytest.mark.asyncio
async def test_poll_separates_static_device_information_from_dynamic_samples(
    database: Database,
) -> None:
    now = datetime.now(UTC)
    reader = _Reader(ModemSnapshot(timestamp=now, metrics={
        "device.information.DeviceName": "H352-381",
        "device.information.SoftwareVersion": "1",
        "device.information.Imei": "123456",
        "device.information.uptime": "1234",
        "device.information.WanIPAddress": "192.0.2.1",
        "device.signal.rsrp": "-90",
    }))
    monitor = Monitor(_settings(), database, modem_reader=reader)
    sample = await monitor.run_modem_poll()
    assert "device.information.Imei" not in sample.metrics
    assert "device.information.SoftwareVersion" not in sample.metrics
    assert sample.metrics["device.information.uptime"] == "1234"
    assert sample.metrics["device.information.WanIPAddress"] == "192.0.2.1"
    assert (await database.get_device_information())["values"]["Imei"] == "123456"


@pytest.mark.asyncio
async def test_information_read_retries_when_first_response_has_no_values(
    database: Database,
) -> None:
    now = datetime.now(UTC)
    reader = _Reader(ModemSnapshot(timestamp=now, metrics={
        "device.information.DeviceName": None,
        "device.information.uptime": "10",
    }))
    monitor = Monitor(_settings(), database, modem_reader=reader)
    await monitor.run_modem_poll()
    reader.result = ModemSnapshot(timestamp=now + timedelta(seconds=60), metrics={
        "device.information.DeviceName": "H352-381",
        "device.information.uptime": "70",
    })
    await monitor.run_modem_poll()
    assert (await database.get_device_information())["values"]["DeviceName"] == "H352-381"


@pytest.mark.asyncio
async def test_reboot_rejects_duplicate_while_request_is_in_flight(database: Database) -> None:
    started = threading.Event()
    release = threading.Event()

    class Reader:
        def reboot(self) -> None:
            started.set()
            release.wait(timeout=2)

    monitor = Monitor(_settings(), database, modem_reader=Reader())
    task = asyncio.create_task(monitor.reboot())
    try:
        assert await asyncio.to_thread(started.wait, 1)
        with pytest.raises(RuntimeError, match="already in progress"):
            await monitor.reboot()
    finally:
        release.set()
        await task


@pytest.mark.asyncio
async def test_reconnect_and_reboot_reject_overlapping_actions(database: Database) -> None:
    started = threading.Event()
    release = threading.Event()

    class Reader:
        def reconnect(self) -> None:
            started.set()
            release.wait(timeout=2)

        def reboot(self) -> None:
            raise AssertionError("Reboot must not run during reconnect")

    monitor = Monitor(_settings(), database, modem_reader=Reader())
    task = asyncio.create_task(monitor.reconnect())
    try:
        assert await asyncio.to_thread(started.wait, 1)
        with pytest.raises(RuntimeError, match="already in progress"):
            await monitor.reconnect()
        with pytest.raises(RuntimeError, match="already in progress"):
            await monitor.reboot()
    finally:
        release.set()
        await task


@pytest.mark.asyncio
async def test_modem_poll_runs_reader_off_event_loop_and_persists_sample(
    database: Database,
) -> None:
    class SlowReader:
        def read(self) -> ModemSnapshot:
            time.sleep(0.2)
            return ModemSnapshot(timestamp=datetime.now(UTC), metrics={"signal": -80})

    monitor = Monitor(_settings(), database, modem_reader=SlowReader())
    poll = asyncio.create_task(monitor.run_modem_poll())
    await asyncio.wait_for(asyncio.sleep(0.01), timeout=0.05)
    assert not poll.done()
    sample = await poll

    assert sample.modem_reachable
    assert sample.metrics == {"signal": -80}
    assert await database.query_samples(
        sample.timestamp - timedelta(seconds=1),
        sample.timestamp + timedelta(seconds=1),
        10,
        0,
    ) == [sample]


@pytest.mark.asyncio
async def test_expected_modem_timeout_is_recorded_as_sanitized_unreachable_sample(
    database: Database,
) -> None:
    monitor = Monitor(
        _settings(),
        database,
        modem_reader=_Reader(Timeout("http://admin:secret@router/private")),
    )

    sample = await monitor.run_modem_poll()

    assert not sample.modem_reachable
    assert sample.read_errors == {"modem": "probe failed"}
    assert "secret" not in repr(sample)
    assert monitor.health_state == "degraded"


@pytest.mark.asyncio
async def test_unexpected_modem_failure_degrades_health_without_logging_error_details(
    database: Database, caplog: pytest.LogCaptureFixture
) -> None:
    monitor = Monitor(
        _settings(),
        database,
        modem_reader=_Reader(ValueError("sensitive modem response")),
    )

    with caplog.at_level(logging.ERROR):
        sample = await monitor.run_modem_poll()

    assert not sample.modem_reachable
    assert sample.read_errors == {"modem": "probe failed"}
    assert monitor.health_state == "degraded"
    assert "Unexpected modem poll failure" in caplog.text
    assert "sensitive modem response" not in caplog.text


@pytest.mark.asyncio
async def test_probe_cycle_persists_both_independent_probe_results(
    database: Database,
) -> None:
    def response(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            204 if request.url.host == "one.example" else 503,
            request=request,
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(response)
    ) as client:
        monitor = Monitor(_settings(), database, http_client=client)
        checks = await monitor.run_probe_cycle()

    assert [check.success for check in checks] == [True, False]
    saved = await database.query_probes(
        min(check.timestamp for check in checks) - timedelta(seconds=1),
        max(check.timestamp for check in checks) + timedelta(seconds=1),
        10,
        0,
    )
    assert saved == checks
    assert monitor.health_state == "healthy"


@pytest.mark.asyncio
async def test_same_host_probes_have_distinct_stable_ids(database: Database) -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(204, request=request))
    ) as client:
        monitor = Monitor(
            _settings(probe_urls=("https://same.example/a", "https://same.example/b")),
            database, http_client=client,
        )
        first = await monitor.run_probe_cycle()
        second = await monitor.run_probe_cycle()
    assert [check.probe_name for check in first] == ["probe-1", "probe-2"]
    assert [check.probe_name for check in second] == ["probe-1", "probe-2"]
    saved = await database.query_probes(
        first[0].timestamp - timedelta(seconds=1),
        second[0].timestamp + timedelta(seconds=1), 10, 0,
    )
    assert [check.probe_name for check in saved] == ["probe-1", "probe-2", "probe-1", "probe-2"]


@pytest.mark.asyncio
async def test_retention_prune_uses_configured_days_and_keeps_open_incidents(
    database: Database,
) -> None:
    now = datetime.now(UTC)
    old = now - timedelta(days=31)
    await database.save_sample(
        SampleRecord(timestamp=old, metrics={}, modem_reachable=False)
    )
    await database.save_probe(
        ProbeCheck(timestamp=old, name="old.example", success=False)
    )

    monitor = Monitor(_settings(retention_days=30), database)
    await monitor.run_retention_prune(now=now)

    with sqlite3.connect(database.path) as connection:
        sample_count = connection.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
        probe_count = connection.execute("SELECT COUNT(*) FROM probe_checks").fetchone()[0]
    assert sample_count == 0
    assert probe_count == 0


@pytest.mark.asyncio
async def test_restart_restores_open_incident_and_recovery_closes_original(
    tmp_path,
) -> None:
    database_path = tmp_path / "persistent-monitor.db"
    first_database = Database(database_path)
    await first_database.initialize()
    statuses = {"one.example": 503, "two.example": 503}

    def response(request: httpx.Request) -> httpx.Response:
        return httpx.Response(statuses[request.url.host], request=request)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(response)
    ) as client:
        first_monitor = Monitor(
            _settings(database_path=database_path),
            first_database,
            http_client=client,
        )
        await first_monitor.initialize()
        for _ in range(3):
            await first_monitor.run_probe_cycle()

        outage_started = datetime.now(UTC) - timedelta(minutes=1)
        first_records = await first_database.query_incidents(
            outage_started, datetime.now(UTC) + timedelta(minutes=1), 10, 0
        )
        assert len(first_records) == 1
        original_incident_id = first_records[0].id
        assert first_records[0].recovered_at is None

        second_database = Database(database_path)
        second_monitor = Monitor(
            _settings(database_path=database_path),
            second_database,
            http_client=client,
        )
        await second_monitor.initialize()
        await second_monitor.run_probe_cycle()

        during_restart = await second_database.query_incidents(
            outage_started, datetime.now(UTC) + timedelta(minutes=1), 10, 0
        )
        assert len(during_restart) == 1
        assert during_restart[0].id == original_incident_id
        assert during_restart[0].recovered_at is None

        statuses["one.example"] = 204
        recovery_checks = await second_monitor.run_probe_cycle()
        after_recovery = await second_database.query_incidents(
            outage_started, datetime.now(UTC) + timedelta(minutes=1), 10, 0
        )

    assert len(after_recovery) == 1
    assert after_recovery[0].id == original_incident_id
    assert after_recovery[0].recovered_at == recovery_checks[0].timestamp
