from datetime import UTC, datetime, timedelta

import httpx
import pytest

from huawei_monitor.db import Database
from huawei_monitor.models import ProbeCheck
from huawei_monitor.probes import OutageDetector, run_probe


@pytest.fixture
async def database(tmp_path):
    database = Database(tmp_path / "monitor.db")
    await database.initialize()
    return database


def _checks(timestamp: datetime, first_success: bool, second_success: bool) -> tuple[ProbeCheck, ...]:
    return (
        ProbeCheck(timestamp=timestamp, name="one.example", success=first_success),
        ProbeCheck(timestamp=timestamp, name="two.example", success=second_success),
    )


@pytest.mark.asyncio
async def test_probe_accepts_http_status_below_400() -> None:
    timestamp = datetime(2026, 1, 1, tzinfo=UTC)
    transport = httpx.MockTransport(
        lambda request: httpx.Response(204, request=request)
    )
    async with httpx.AsyncClient(transport=transport) as client:
        check = await run_probe(client, "https://one.example/check", timestamp)

    assert check.success
    assert check.timestamp == timestamp
    assert check.name == "one.example"
    assert check.error is None


@pytest.mark.asyncio
async def test_probe_rejects_non_https_url() -> None:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(204, request=request)
        )
    ) as client:
        with pytest.raises(ValueError, match="HTTPS"):
            await run_probe(client, "http://one.example/check", datetime.now(UTC))


@pytest.mark.asyncio
async def test_probe_marks_http_error_status_as_failure() -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(503, request=request)
    )
    async with httpx.AsyncClient(transport=transport) as client:
        check = await run_probe(
            client, "https://one.example/check", datetime.now(UTC)
        )

    assert not check.success
    assert check.error == "probe failed"


@pytest.mark.asyncio
async def test_probe_sanitizes_timeout_failure() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout(
            "timeout for https://user:password@one.example/?token=private",
            request=request,
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout)) as client:
        check = await run_probe(
            client, "https://one.example/check", datetime.now(UTC)
        )

    assert not check.success
    assert check.error == "probe failed"
    assert "password" not in repr(check)
    assert "private" not in repr(check)


@pytest.mark.asyncio
async def test_single_success_prevents_false_positive_incident(database: Database) -> None:
    detector = OutageDetector(database)
    start = datetime(2026, 1, 1, tzinfo=UTC)

    assert await detector.observe(_checks(start, False, False)) is None
    assert await detector.observe(_checks(start + timedelta(seconds=15), True, False)) is None
    assert await detector.observe(_checks(start + timedelta(seconds=30), False, False)) is None
    assert await detector.observe(_checks(start + timedelta(seconds=45), False, False)) is None

    incidents = await database.query_incidents(start, start + timedelta(minutes=1), 10, 0)
    assert incidents == []


@pytest.mark.asyncio
async def test_incident_opens_on_third_failure_at_first_failure_and_closes_on_recovery(
    database: Database,
) -> None:
    detector = OutageDetector(database)
    start = datetime(2026, 1, 1, tzinfo=UTC)

    assert await detector.observe(_checks(start, False, False)) is None
    assert await detector.observe(_checks(start + timedelta(seconds=15), False, False)) is None
    opened = await detector.observe(_checks(start + timedelta(seconds=30), False, False))

    assert opened is not None
    assert opened.opened
    assert opened.timestamp == start
    assert opened.incident_id > 0

    recovered_at = start + timedelta(seconds=45)
    closed = await detector.observe(_checks(recovered_at, True, False))

    assert closed is not None
    assert not closed.opened
    assert closed.incident_id == opened.incident_id
    assert closed.timestamp == recovered_at
    incidents = await database.query_incidents(start, recovered_at, 10, 0)
    assert len(incidents) == 1
    assert incidents[0].started_at == start
    assert incidents[0].recovered_at == recovered_at
