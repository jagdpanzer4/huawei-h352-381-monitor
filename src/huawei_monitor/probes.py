from collections.abc import Sequence
from datetime import datetime

import httpx
from pydantic import AnyHttpUrl

from huawei_monitor.db import Database
from huawei_monitor.models import IncidentRecord, IncidentTransition, ProbeCheck


PROBE_TIMEOUT_SECONDS = 5.0
REQUIRED_FAILURES = 3


def _probe_name(url: str | AnyHttpUrl | httpx.URL) -> str:
    return httpx.URL(str(url)).host or "probe"


async def run_probe(
    client: httpx.AsyncClient,
    url: str | AnyHttpUrl | httpx.URL,
    checked_at: datetime,
) -> ProbeCheck:
    parsed_url = httpx.URL(str(url))
    if parsed_url.scheme != "https":
        raise ValueError("probe URL must use HTTPS")
    name = _probe_name(parsed_url)
    try:
        response = await client.get(str(parsed_url), timeout=PROBE_TIMEOUT_SECONDS)
    except httpx.RequestError as error:
        return ProbeCheck(
            timestamp=checked_at, name=name, success=False, error=str(error)
        )

    success = response.status_code < 400
    return ProbeCheck(
        timestamp=checked_at,
        name=name,
        success=success,
        error=None if success else f"HTTP status {response.status_code}",
    )


class OutageDetector:
    def __init__(self, database: Database) -> None:
        self._database = database
        self._consecutive_failures = 0
        self._first_failure_at: datetime | None = None
        self._incident_id: int | None = None
        self._restored = False

    async def restore(self) -> None:
        if self._restored:
            return
        incident = await self._database.get_open_incident("internet")
        if incident is not None:
            if incident.id is None:
                raise RuntimeError("persisted open incident has no identifier")
            self._incident_id = incident.id
        self._restored = True

    async def observe(
        self, checks: Sequence[ProbeCheck]
    ) -> IncidentTransition | None:
        await self.restore()
        if len(checks) != 2:
            raise ValueError("exactly two independent probe checks are required")

        cycle_at = max(check.timestamp for check in checks)
        both_failed = not any(check.success for check in checks)

        if self._incident_id is not None:
            if both_failed:
                return None
            incident_id = self._incident_id
            await self._database.close_incident(incident_id, cycle_at)
            self._incident_id = None
            self._consecutive_failures = 0
            self._first_failure_at = None
            return IncidentTransition(
                opened=False, incident_id=incident_id, timestamp=cycle_at
            )

        if not both_failed:
            self._consecutive_failures = 0
            self._first_failure_at = None
            return None

        if self._consecutive_failures == 0:
            self._first_failure_at = min(check.timestamp for check in checks)
        self._consecutive_failures += 1
        if self._consecutive_failures < REQUIRED_FAILURES:
            return None

        started_at = self._first_failure_at
        if started_at is None:
            raise RuntimeError("outage start timestamp was not recorded")
        incident_id = await self._database.open_incident(
            IncidentRecord(started_at=started_at, incident_type="internet")
        )
        self._incident_id = incident_id
        return IncidentTransition(
            opened=True, incident_id=incident_id, timestamp=started_at
        )
