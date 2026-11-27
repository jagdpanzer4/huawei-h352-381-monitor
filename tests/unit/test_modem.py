from types import SimpleNamespace
from unittest.mock import patch

import pytest
from huawei_lte_api.exceptions import (
    ResponseErrorNotSupportedException,
    ResponseErrorException,
)
from huawei_lte_api.enums.device import ControlModeEnum

from huawei_monitor.modem import ModemReader


def test_reboot_sends_only_the_explicit_reboot_control() -> None:
    client = make_client()
    calls = []
    client.device.set_control = calls.append
    with patch("huawei_monitor.modem.Connection"), patch(
        "huawei_monitor.modem.Client", return_value=client
    ):
        ModemReader("http://router", "user", "secret").reboot()
    assert calls == [ControlModeEnum.REBOOT]


def test_reconnect_accepts_only_modem_ok_response() -> None:
    client = make_client()
    calls = []

    def reconnect():
        calls.append("reconnect")
        return "OK"

    client.net.reconnect = reconnect
    with patch("huawei_monitor.modem.Connection"), patch(
        "huawei_monitor.modem.Client", return_value=client
    ):
        ModemReader("http://router", "user", "secret").reconnect()
    assert calls == ["reconnect"]


@pytest.mark.parametrize("response", ["ERROR", "", None, {"result": "OK"}])
def test_reconnect_rejects_unexpected_modem_responses(response) -> None:
    client = make_client()
    client.net.reconnect = lambda: response
    with patch("huawei_monitor.modem.Connection"), patch(
        "huawei_monitor.modem.Client", return_value=client
    ):
        with pytest.raises(ValueError, match="Unexpected modem reconnect response"):
            ModemReader("http://router", "user", "secret").reconnect()


def make_client() -> SimpleNamespace:
    return SimpleNamespace(
        device=SimpleNamespace(
            information=lambda: {
                "DeviceName": "H352-381",
                "SerialNumber": "private-serial",
                "optional": None,
            },
            signal=lambda: {"rsrp": -82, "rsrq": -11.5},
        ),
        monitoring=SimpleNamespace(
            status=lambda: {"CurrentConnectTime": 120, "TotalUpload": 7},
            traffic_statistics=lambda: {},
        ),
        net=SimpleNamespace(
            net_mode=lambda: {"NetworkMode": "5G"},
            current_plmn=lambda: {"Numeric": "00101"},
        ),
    )


def test_read_flattens_available_fields_with_stable_namespaced_keys() -> None:
    client = make_client()
    with (
        patch("huawei_monitor.modem.Connection") as connection_class,
        patch("huawei_monitor.modem.Client", return_value=client) as client_class,
    ):
        connection_class.return_value.__enter__.return_value = (
            connection_class.return_value
        )
        snapshot = ModemReader("http://router", "user", "secret").read()

    connection_class.assert_called_once_with(
        "http://router", username="user", password="secret", timeout=5
    )
    client_class.assert_called_once_with(connection_class.return_value)
    assert snapshot.metrics == {
        "device.information.DeviceName": "H352-381",
        "device.information.SerialNumber": "private-serial",
        "device.information.optional": None,
        "device.signal.rsrp": -82,
        "device.signal.rsrq": -11.5,
        "monitoring.status.CurrentConnectTime": 120,
        "monitoring.status.TotalUpload": 7,
        "net.net_mode.NetworkMode": "5G",
        "net.current_plmn.Numeric": "00101",
    }
    assert snapshot.read_errors == {}


def test_read_includes_traffic_statistics_with_namespaced_keys() -> None:
    client = make_client()
    client.monitoring.traffic_statistics = lambda: {
        "CurrentDownloadRate": "125",
        "CurrentUploadRate": "8",
    }

    with (
        patch("huawei_monitor.modem.Connection"),
        patch("huawei_monitor.modem.Client", return_value=client),
    ):
        snapshot = ModemReader("http://router", "user", "secret").read()

    assert snapshot.metrics["monitoring.traffic_statistics.CurrentDownloadRate"] == "125"
    assert snapshot.metrics["monitoring.traffic_statistics.CurrentUploadRate"] == "8"


def test_unsupported_traffic_statistics_does_not_disrupt_other_reads() -> None:
    client = make_client()

    def unsupported() -> dict[str, object]:
        raise ResponseErrorNotSupportedException("unsupported response", 100002)

    client.monitoring.traffic_statistics = unsupported
    with (
        patch("huawei_monitor.modem.Connection"),
        patch("huawei_monitor.modem.Client", return_value=client),
    ):
        snapshot = ModemReader("http://router", "user", "secret").read()

    assert "monitoring.status.CurrentConnectTime" in snapshot.metrics
    assert "device.signal.rsrp" in snapshot.metrics
    assert snapshot.read_errors["monitoring.traffic_statistics"] == "not supported"


def test_malformed_traffic_statistics_does_not_disrupt_other_reads() -> None:
    client = make_client()
    client.monitoring.traffic_statistics = lambda: ["unexpected", "response"]

    with (
        patch("huawei_monitor.modem.Connection"),
        patch("huawei_monitor.modem.Client", return_value=client),
    ):
        snapshot = ModemReader("http://router", "user", "secret").read()

    assert "monitoring.status.CurrentConnectTime" in snapshot.metrics
    assert "device.signal.rsrp" in snapshot.metrics
    assert snapshot.read_errors["monitoring.traffic_statistics"] == "probe failed"


def test_unsupported_response_marks_only_its_group_unavailable() -> None:
    client = make_client()

    def unsupported() -> dict[str, object]:
        raise ResponseErrorNotSupportedException("unsupported response", 100002)

    client.device.signal = unsupported
    with (
        patch("huawei_monitor.modem.Connection"),
        patch("huawei_monitor.modem.Client", return_value=client),
    ):
        snapshot = ModemReader("http://router", "user", "secret").read()

    assert "device.information.DeviceName" in snapshot.metrics
    assert "monitoring.status.CurrentConnectTime" in snapshot.metrics
    assert "net.net_mode.NetworkMode" in snapshot.metrics
    assert "net.current_plmn.Numeric" in snapshot.metrics
    assert "device.signal.rsrp" not in snapshot.metrics
    assert snapshot.read_errors == {"device.signal": "not supported"}


@pytest.mark.parametrize(
    "failure",
    [
        ResponseErrorException("authentication failed; password=secret", 108001),
        TimeoutError("timed out while using http://user:secret@router/private"),
    ],
)
def test_authentication_and_timeout_failures_are_explicit_and_sanitized(
    failure: Exception,
) -> None:
    client = make_client()

    def failed() -> dict[str, object]:
        raise failure

    client.device.information = failed
    with (
        patch("huawei_monitor.modem.Connection"),
        patch("huawei_monitor.modem.Client", return_value=client),
    ):
        snapshot = ModemReader("http://router", "user", "secret").read()

    assert snapshot.read_errors["device.information"] == "probe failed"
    assert "secret" not in repr(snapshot)
    assert "authentication failed" not in repr(snapshot)
    assert "timed out" not in repr(snapshot)
    assert "device.information.DeviceName" not in snapshot.metrics
    assert snapshot.metrics


def test_unexpected_reader_failure_is_not_hidden_as_a_partial_snapshot() -> None:
    client = make_client()

    def unexpected() -> dict[str, object]:
        raise ValueError("unexpected response shape")

    client.device.signal = unexpected
    with (
        patch("huawei_monitor.modem.Connection"),
        patch("huawei_monitor.modem.Client", return_value=client),
    ):
        with pytest.raises(ValueError, match="unexpected response shape"):
            ModemReader("http://router", "user", "secret").read()


def test_non_mapping_response_from_other_read_group_still_raises_type_error() -> None:
    client = make_client()
    client.device.signal = lambda: ["unexpected", "response"]

    with (
        patch("huawei_monitor.modem.Connection"),
        patch("huawei_monitor.modem.Client", return_value=client),
    ):
        with pytest.raises(TypeError, match="response is not a mapping"):
            ModemReader("http://router", "user", "secret").read()
