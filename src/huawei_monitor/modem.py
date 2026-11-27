from collections.abc import Mapping
from datetime import UTC, datetime

from huawei_lte_api.Client import Client
from huawei_lte_api.Connection import Connection
from huawei_lte_api.enums.device import ControlModeEnum
from huawei_lte_api.exceptions import (
    ResponseErrorException,
    ResponseErrorNotSupportedException,
)
from requests.exceptions import RequestException

from huawei_monitor.models import ModemSnapshot


_READS = (
    ("device.information", ("device", "information")),
    ("device.signal", ("device", "signal")),
    ("monitoring.status", ("monitoring", "status")),
    ("monitoring.traffic_statistics", ("monitoring", "traffic_statistics")),
    ("net.net_mode", ("net", "net_mode")),
    ("net.current_plmn", ("net", "current_plmn")),
)


def _add_metrics(
    metrics: dict[str, str | int | float | bool | None],
    namespace: str,
    values: Mapping[object, object],
) -> None:
    for name, value in values.items():
        key = f"{namespace}.{name}"
        if isinstance(value, Mapping):
            _add_metrics(metrics, key, value)
        elif value is None or isinstance(value, (str, int, float, bool)):
            metrics[key] = value


class ModemReader:
    def __init__(self, url: str, username: str = "", password: str = "") -> None:
        self._url = url
        self._username = username
        self._password = password

    def reboot(self) -> None:
        with Connection(
            self._url, username=self._username, password=self._password, timeout=5
        ) as connection:
            Client(connection).device.set_control(ControlModeEnum.REBOOT)

    def reconnect(self) -> None:
        with Connection(
            self._url, username=self._username, password=self._password, timeout=5
        ) as connection:
            response = Client(connection).net.reconnect()
            if response != "OK":
                raise ValueError("Unexpected modem reconnect response")

    def read(self) -> ModemSnapshot:
        metrics: dict[str, str | int | float | bool | None] = {}
        read_errors: dict[str, str] = {}

        with Connection(
            self._url,
            username=self._username,
            password=self._password,
            timeout=5,
        ) as connection:
            client = Client(connection)
            for namespace, (section, method) in _READS:
                try:
                    response = getattr(getattr(client, section), method)()
                    if not isinstance(response, Mapping):
                        if namespace == "monitoring.traffic_statistics":
                            read_errors[namespace] = "probe failed"
                            continue
                        raise TypeError("response is not a mapping")
                    _add_metrics(metrics, namespace, response)
                except ResponseErrorNotSupportedException:
                    read_errors[namespace] = "not supported"
                except (RequestException, ResponseErrorException, TimeoutError):
                    read_errors[namespace] = "probe failed"

        return ModemSnapshot(
            timestamp=datetime.now(UTC),
            metrics=metrics,
            read_errors=read_errors,
        )
