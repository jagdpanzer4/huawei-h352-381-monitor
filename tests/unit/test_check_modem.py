from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from huawei_monitor.check_modem import main
from huawei_monitor.models import ModemSnapshot


def test_checker_requires_explicit_url_without_attempting_a_connection(
    monkeypatch, capsys
) -> None:
    monkeypatch.delenv("MODEM_URL", raising=False)

    with patch("huawei_monitor.check_modem.ModemReader") as reader:
        result = main()

    assert result == 2
    reader.assert_not_called()
    assert "no modem connection was attempted" in capsys.readouterr().out


def test_checker_reports_model_fields_and_sanitized_errors(
    monkeypatch, capsys
) -> None:
    monkeypatch.setenv("MODEM_URL", "http://router")
    monkeypatch.setenv("MODEM_USERNAME", "private-user")
    monkeypatch.setenv("MODEM_PASSWORD", "private-password")
    snapshot = ModemSnapshot(
        timestamp=datetime.now(UTC),
        metrics={
            "device.information.DeviceName": "H352-381",
            "device.information.SerialNumber": "private-serial",
            "device.signal.rsrp": -82,
        },
        read_errors={"net.current_plmn": "probe failed"},
    )

    with patch(
        "huawei_monitor.check_modem.ModemReader"
    ) as reader_class:
        reader_class.return_value.read.return_value = snapshot
        result = main()

    output = capsys.readouterr().out
    assert result == 1
    reader_class.assert_called_once_with(
        "http://router", "private-user", "private-password"
    )
    assert "Detected model: H352-381" in output
    assert "H352-381 compatibility: PARTIAL" in output
    assert "- device.signal.rsrp" in output
    assert "- net.current_plmn: probe failed" in output
    assert "private-password" not in output
    assert "private-user" not in output
    assert "private-serial" not in output


def test_checker_does_not_infer_model_from_non_model_values(
    monkeypatch, capsys
) -> None:
    monkeypatch.setenv("MODEM_URL", "http://router")
    snapshot = ModemSnapshot(
        timestamp=datetime.now(UTC),
        metrics={
            "device.information.SerialNumber": "H352-381-private-serial",
            "device.information.Imei": "H352-381-private-imei",
            "device.information.WanIPAddress": "H352-381-private-address",
            "device.information.notes": "H352-381 arbitrary text",
        },
    )

    with patch(
        "huawei_monitor.check_modem.ModemReader"
    ) as reader_class:
        reader_class.return_value.read.return_value = snapshot
        result = main()

    output = capsys.readouterr().out
    assert result == 1
    assert "Detected model: unknown" in output
    assert "H352-381 compatibility: UNVERIFIED" in output


def test_checker_exits_nonzero_for_a_different_recognized_model(
    monkeypatch, capsys
) -> None:
    monkeypatch.setenv("MODEM_URL", "http://router")
    snapshot = ModemSnapshot(
        timestamp=datetime.now(UTC),
        metrics={"device.information.DeviceName": "B310s-22"},
    )

    with patch(
        "huawei_monitor.check_modem.ModemReader"
    ) as reader_class:
        reader_class.return_value.read.return_value = snapshot
        result = main()

    output = capsys.readouterr().out
    assert result == 1
    assert "Detected model: B310s-22" in output
    assert "H352-381 compatibility: UNVERIFIED" in output


def test_checker_requires_exact_h352_model_identifier(monkeypatch, capsys) -> None:
    monkeypatch.setenv("MODEM_URL", "http://router")
    snapshot = ModemSnapshot(
        timestamp=datetime.now(UTC),
        metrics={"device.information.DeviceName": "Not H352-381"},
    )

    with patch(
        "huawei_monitor.check_modem.ModemReader"
    ) as reader_class:
        reader_class.return_value.read.return_value = snapshot
        result = main()

    output = capsys.readouterr().out
    assert result == 1
    assert "H352-381 compatibility: UNVERIFIED" in output


def test_checker_rejects_multiline_model_identifier(monkeypatch, capsys) -> None:
    monkeypatch.setenv("MODEM_URL", "http://router")
    snapshot = ModemSnapshot(
        timestamp=datetime.now(UTC),
        metrics={
            "device.information.DeviceName": "H352-381\nNot H352-381",
        },
    )

    with patch(
        "huawei_monitor.check_modem.ModemReader"
    ) as reader_class:
        reader_class.return_value.read.return_value = snapshot
        result = main()

    output = capsys.readouterr().out
    assert result == 1
    assert "Detected model: unknown" in output
    assert "H352-381 compatibility: UNVERIFIED" in output


def test_checker_rejects_leading_newline_model_identifier(
    monkeypatch, capsys
) -> None:
    monkeypatch.setenv("MODEM_URL", "http://router")
    snapshot = ModemSnapshot(
        timestamp=datetime.now(UTC),
        metrics={"device.information.DeviceName": "\nH352-381"},
    )

    with patch(
        "huawei_monitor.check_modem.ModemReader"
    ) as reader_class:
        reader_class.return_value.read.return_value = snapshot
        result = main()

    output = capsys.readouterr().out
    assert result == 1
    assert "Detected model: unknown" in output
    assert "H352-381 compatibility: UNVERIFIED" in output


def test_checker_rejects_conflicting_model_fields(monkeypatch, capsys) -> None:
    monkeypatch.setenv("MODEM_URL", "http://router")
    snapshot = ModemSnapshot(
        timestamp=datetime.now(UTC),
        metrics={
            "device.information.DeviceName": "H352-381",
            "device.information.Model": "B310s-22",
        },
    )

    with patch(
        "huawei_monitor.check_modem.ModemReader"
    ) as reader_class:
        reader_class.return_value.read.return_value = snapshot
        result = main()

    output = capsys.readouterr().out
    assert result == 1
    assert "Detected model: unknown" in output
    assert "H352-381 compatibility: UNVERIFIED" in output


def test_checker_accepts_exact_normalized_h352_model(monkeypatch, capsys) -> None:
    monkeypatch.setenv("MODEM_URL", "http://router")
    snapshot = ModemSnapshot(
        timestamp=datetime.now(UTC),
        metrics={
            "device.information.DeviceName": "  h352 381  ",
            "device.signal.rsrp": -82,
        },
    )

    with patch(
        "huawei_monitor.check_modem.ModemReader"
    ) as reader_class:
        reader_class.return_value.read.return_value = snapshot
        result = main()

    output = capsys.readouterr().out
    assert result == 0
    assert "Detected model: h352 381" in output
    assert "H352-381 compatibility: CONFIRMED" in output


@pytest.mark.parametrize("model_value", ["", "   "])
def test_checker_treats_empty_model_as_unknown(
    monkeypatch, capsys, model_value: str
) -> None:
    monkeypatch.setenv("MODEM_URL", "http://router")
    snapshot = ModemSnapshot(
        timestamp=datetime.now(UTC),
        metrics={"device.information.DeviceName": model_value},
    )

    with patch(
        "huawei_monitor.check_modem.ModemReader"
    ) as reader_class:
        reader_class.return_value.read.return_value = snapshot
        result = main()

    output = capsys.readouterr().out
    assert result == 1
    assert "Detected model: unknown" in output
    assert "H352-381 compatibility: UNVERIFIED" in output
