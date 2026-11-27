import asyncio
import logging
import traceback
from datetime import UTC, date, datetime, timedelta
from typing import Awaitable, Callable

import httpx
from pydantic import AnyHttpUrl
from huawei_lte_api.exceptions import (
    LoginErrorAlreadyLoginException,
    LoginErrorInvalidCredentialsException,
    LoginErrorUsernamePasswordModifyException,
    LoginErrorUsernamePasswordOverrunException,
    ResponseErrorLoginCsrfException,
    ResponseErrorLoginRequiredException,
    ResponseErrorNotSupportedException,
)
from requests.exceptions import RequestException

from huawei_monitor.config import Settings
from huawei_monitor.db import Database
from huawei_monitor.models import ModemSnapshot, ProbeCheck, SampleRecord
from huawei_monitor.modem import ModemReader
from huawei_monitor.probes import OutageDetector, _probe_name, run_probe
from huawei_monitor.traffic import WARSAW
from huawei_monitor.traffic_service import finalize_traffic_day


_LOGGER = logging.getLogger(__name__)
_EXPECTED_MODEM_FAILURES = (
    RequestException,
    TimeoutError,
    LoginErrorAlreadyLoginException,
    LoginErrorInvalidCredentialsException,
    LoginErrorUsernamePasswordModifyException,
    LoginErrorUsernamePasswordOverrunException,
    ResponseErrorLoginCsrfException,
    ResponseErrorLoginRequiredException,
    ResponseErrorNotSupportedException,
)
_RETENTION_INTERVAL_SECONDS = 24 * 60 * 60
_DEVICE_INFORMATION_FIELDS = {
    "DeviceName", "SerialNumber", "Imei", "HardwareVersion",
    "SoftwareVersion", "WebUIVersion", "Iccid", "ProductFamily",
}
_DYNAMIC_INFORMATION_FIELDS = {
    "uptime", "WanIPAddress", "WanIPv6Address", "wan_dns_address",
    "wan_ipv6_dns_address", "workmode",
}


class ModemActionInProgress(RuntimeError):
    pass


def _log_unexpected_failure(operation: str, error: Exception) -> None:
    stack = "".join(traceback.format_tb(error.__traceback__))
    _LOGGER.error("Unexpected %s failure\n%s", operation, stack)


def _safe_read_errors(read_errors: dict[str, str]) -> dict[str, str]:
    return {
        key: "not supported" if error == "not supported" else "probe failed"
        for key, error in read_errors.items()
        if error
    }


class Monitor:
    def __init__(
        self,
        settings: Settings,
        database: Database,
        modem_reader: ModemReader | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self.database = database
        self.modem_reader = modem_reader or ModemReader(
            str(settings.modem_url), settings.modem_username, settings.modem_password
        )
        self.http_client = http_client
        self.outage_detector = OutageDetector(database)
        self._health_issues: set[str] = set()
        self._device_info_last_read: datetime | None = None
        self._modem_was_reachable = False
        self.modem_lock = asyncio.Lock()
        self._action_lock = asyncio.Lock()
        self._traffic_day: date | None = None

    @property
    def health_state(self) -> str:
        return "degraded" if self._health_issues else "healthy"

    def _mark_degraded(self, component: str) -> None:
        self._health_issues.add(component)

    def _mark_healthy(self, component: str) -> None:
        self._health_issues.discard(component)

    async def reboot(self) -> None:
        if self._action_lock.locked():
            raise ModemActionInProgress("modem action already in progress")
        async with self._action_lock:
            async with self.modem_lock:
                await asyncio.to_thread(self.modem_reader.reboot)

    async def reconnect(self) -> None:
        if self._action_lock.locked():
            raise ModemActionInProgress("modem action already in progress")
        async with self._action_lock:
            async with self.modem_lock:
                await asyncio.to_thread(self.modem_reader.reconnect)

    async def run_modem_poll(self) -> SampleRecord:
        try:
            async with self.modem_lock:
                snapshot = await asyncio.to_thread(self.modem_reader.read)
        except _EXPECTED_MODEM_FAILURES as error:
            self._mark_degraded("modem")
            read_errors = {
                "modem": (
                    "not supported"
                    if isinstance(error, ResponseErrorNotSupportedException)
                    else "probe failed"
                )
            }
            sample = SampleRecord(
                timestamp=datetime.now(UTC),
                metrics={},
                read_errors=read_errors,
                modem_reachable=isinstance(error, ResponseErrorNotSupportedException),
            )
        except Exception as error:
            _log_unexpected_failure("modem poll", error)
            self._mark_degraded("modem")
            sample = SampleRecord(
                timestamp=datetime.now(UTC),
                metrics={},
                read_errors={"modem": "probe failed"},
                modem_reachable=False,
            )
        else:
            safe_errors = _safe_read_errors(snapshot.read_errors)
            reachable = bool(snapshot.metrics) or (
                bool(safe_errors)
                and all(error == "not supported" for error in safe_errors.values())
            )
            if safe_errors or not reachable:
                self._mark_degraded("modem")
            else:
                self._mark_healthy("modem")
            prefix = "device.information."
            information = {
                name.removeprefix(prefix): value
                for name, value in snapshot.metrics.items()
                if name.startswith(prefix)
                and name.removeprefix(prefix) in _DEVICE_INFORMATION_FIELDS
                and value is not None
                and (not isinstance(value, str) or value.strip())
            }
            if information and (
                self._device_info_last_read is None
                or not self._modem_was_reachable
                or snapshot.timestamp - self._device_info_last_read >= timedelta(days=1)
            ):
                await self.database.save_device_information(snapshot.timestamp, information)
                self._device_info_last_read = snapshot.timestamp
            dynamic_metrics = {
                name: value for name, value in snapshot.metrics.items()
                if not name.startswith(prefix)
                or name.removeprefix(prefix) in _DYNAMIC_INFORMATION_FIELDS
            }
            sample = SampleRecord(
                timestamp=snapshot.timestamp,
                metrics=dynamic_metrics,
                read_errors=safe_errors,
                modem_reachable=reachable,
            )

        self._modem_was_reachable = sample.modem_reachable
        if self._traffic_day is None:
            previous_sample = await self.database.get_latest_sample()
            if previous_sample is not None:
                self._traffic_day = previous_sample.timestamp.astimezone(WARSAW).date()
        sample_day = sample.timestamp.astimezone(WARSAW).date()
        try:
            await self.database.save_sample(sample)
            if self._traffic_day is not None and self._traffic_day < sample_day:
                for day in {self._traffic_day, sample_day - timedelta(days=1)}:
                    await finalize_traffic_day(
                        self.database, day, self.settings.sample_interval_seconds
                    )
        except Exception as error:
            _log_unexpected_failure("sample persistence", error)
            self._mark_degraded("database")
            raise
        if self._traffic_day is None or sample_day > self._traffic_day:
            self._traffic_day = sample_day
        self._mark_healthy("database")
        return sample

    async def run_probe_cycle(self) -> list[ProbeCheck]:
        checked_at = datetime.now(UTC)
        unexpected_failure = False

        async def check(client: httpx.AsyncClient, url: AnyHttpUrl, index: int) -> ProbeCheck:
            nonlocal unexpected_failure
            try:
                result = await run_probe(client, url, checked_at)
                return result.model_copy(update={"probe_name": f"probe-{index}"})
            except Exception as error:
                unexpected_failure = True
                _log_unexpected_failure("connectivity probe", error)
                self._mark_degraded("probe")
                return ProbeCheck(
                    timestamp=checked_at,
                    name=_probe_name(str(url)),
                    probe_name=f"probe-{index}",
                    success=False,
                    error="unexpected probe failure",
                )

        if self.http_client is None:
            async with httpx.AsyncClient() as client:
                checks = await asyncio.gather(
                    *(check(client, url, index) for index, url in enumerate(self.settings.probe_urls, 1))
                )
        else:
            checks = await asyncio.gather(
                *(check(self.http_client, url, index) for index, url in enumerate(self.settings.probe_urls, 1))
            )

        try:
            for result in checks:
                await self.database.save_probe(result)
            await self.outage_detector.observe(checks)
        except Exception as error:
            _log_unexpected_failure("probe persistence", error)
            self._mark_degraded("database")
            raise
        self._mark_healthy("database")

        if unexpected_failure or not any(check.success for check in checks):
            self._mark_degraded("probe")
        else:
            self._mark_healthy("probe")
        return checks

    async def run_retention_prune(self, now: datetime | None = None) -> dict[str, int]:
        current_time = now or datetime.now(UTC)
        cutoff = current_time - timedelta(days=self.settings.retention_days)
        try:
            deleted = await self.database.prune_before(cutoff)
        except Exception as error:
            _log_unexpected_failure("retention pruning", error)
            self._mark_degraded("database")
            raise
        self._mark_healthy("database")
        return deleted

    async def _periodic_loop(
        self, interval: int, operation: Callable[[], Awaitable[object]], name: str
    ) -> None:
        loop = asyncio.get_running_loop()
        next_run = loop.time()
        while True:
            try:
                await operation()
            except Exception as error:
                _log_unexpected_failure(name, error)
                self._mark_degraded(name)

            next_run += interval
            delay = next_run - loop.time()
            if delay <= 0:
                next_run = loop.time() + interval
                delay = interval
            await asyncio.sleep(delay)

    async def modem_poll_loop(self) -> None:
        await self._periodic_loop(
            self.settings.sample_interval_seconds, self.run_modem_poll, "modem poll"
        )

    async def probe_loop(self) -> None:
        await self._periodic_loop(
            self.settings.probe_interval_seconds, self.run_probe_cycle, "probe cycle"
        )

    async def retention_loop(self) -> None:
        await self._periodic_loop(
            _RETENTION_INTERVAL_SECONDS, self.run_retention_prune, "retention pruning"
        )

    async def run(self) -> None:
        await self.initialize()
        await asyncio.gather(
            self.modem_poll_loop(), self.probe_loop(), self.retention_loop()
        )

    async def initialize(self) -> None:
        await self.database.initialize()
        await self.outage_detector.restore()
        yesterday = datetime.now(WARSAW).date() - timedelta(days=1)
        await finalize_traffic_day(self.database, yesterday, self.settings.sample_interval_seconds)
