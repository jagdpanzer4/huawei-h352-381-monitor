import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from huawei_monitor.models import ProbeCheck, SampleRecord

from conftest import API_TOKEN, MODEM_PASSWORD, IdleMonitor
from fastapi.testclient import TestClient

from huawei_monitor.api import create_app
from huawei_monitor.config import Settings
from huawei_monitor.db import Database
from huawei_monitor import main


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/status",
        "/api/v1/incidents",
        "/api/v1/samples",
        "/api/v1/probes",
        "/api/v1/summary",
        "/api/v1/export.csv",
    ],
)
def test_data_routes_reject_missing_and_invalid_bearer_tokens(api_client, path):
    client, _, _ = api_client

    missing = client.get(path)
    invalid = client.get(path, headers={"Authorization": "Bearer wrong-token"})

    assert missing.status_code == 401
    assert invalid.status_code == 401
    assert missing.headers["www-authenticate"] == "Bearer"
    assert API_TOKEN not in missing.text + invalid.text


def test_health_is_public_but_does_not_expose_secrets_or_private_metrics(api_client):
    client, database, _ = api_client
    now = datetime.now(UTC).replace(microsecond=0)
    asyncio.run(
        database.save_sample(
            SampleRecord(
                timestamp=now,
                modem_reachable=True,
                metrics={
                    "device.signal.secret_probe": MODEM_PASSWORD,
                    "device.signal.token_probe": API_TOKEN,
                },
            )
        )
    )

    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy", "collector": "healthy"}
    assert API_TOKEN not in response.text
    assert MODEM_PASSWORD not in response.text
    assert "secret_probe" not in response.text
    assert "token_probe" not in response.text


def test_valid_bearer_token_returns_typed_status_without_settings(api_client, auth_headers):
    client, database, _ = api_client
    now = datetime.now(UTC).replace(microsecond=0)
    asyncio.run(
        database.save_sample(
            SampleRecord(
                timestamp=now,
                modem_reachable=True,
                metrics={"device.signal.rsrp": -83},
            )
        )
    )
    asyncio.run(
        database.save_probe(
            ProbeCheck(timestamp=now, name="probe-a", success=True)
        )
    )

    response = client.get("/api/v1/status", headers=auth_headers)

    assert response.status_code == 200
    assert response.json() == {
        "modem_reachable": True,
        "internet_available": True,
        "last_sample_at": now.isoformat().replace("+00:00", "Z"),
        "retention_days": 90,
        "sample_interval_seconds": 60,
        "probe_interval_seconds": 15,
        "outage_warning": False,
        "metrics": {"device.signal.rsrp": -83},
    }
    assert API_TOKEN not in response.text
    assert MODEM_PASSWORD not in response.text


def test_status_does_not_expose_data_older_than_retention(api_client, auth_headers):
    client, database, _ = api_client
    old = datetime.now(UTC).replace(microsecond=0) - timedelta(days=91)
    asyncio.run(
        database.save_sample(
            SampleRecord(
                timestamp=old,
                modem_reachable=True,
                metrics={"device.signal.rsrp": -83},
            )
        )
    )
    asyncio.run(database.save_probe(ProbeCheck(timestamp=old, name="probe-a", success=True)))

    response = client.get("/api/v1/status", headers=auth_headers)

    assert response.status_code == 200
    assert response.json() == {
        "modem_reachable": None,
        "internet_available": None,
        "last_sample_at": None,
        "retention_days": 90,
        "sample_interval_seconds": 60,
        "probe_interval_seconds": 15,
        "outage_warning": False,
        "metrics": {},
    }


def test_lifespan_initializes_and_stops_monitor(api_client):
    _, _, monitor = api_client

    assert monitor.started


def test_lifespan_stops_monitor_task(tmp_path):
    database = Database(tmp_path / "lifespan.db")
    monitor = IdleMonitor()
    app = create_app(
        settings=Settings(api_token=API_TOKEN, database_path=database.path),
        database=database,
        monitor=monitor,
    )

    with TestClient(app):
        assert monitor.started

    assert monitor.stopped


def test_data_responses_never_echo_configured_credentials(api_client, auth_headers):
    client, database, _ = api_client
    now = datetime.now(UTC).replace(microsecond=0)
    asyncio.run(
        database.save_sample(
            SampleRecord(
                timestamp=now,
                modem_reachable=True,
                metrics={
                    "device.signal.password_field": MODEM_PASSWORD,
                    "device.signal.token_field": API_TOKEN,
                },
            )
        )
    )
    start = now - timedelta(minutes=1)
    params = {"start": start.isoformat(), "end": now.isoformat()}

    responses = [
        client.get("/api/v1/status", headers=auth_headers),
        client.get("/api/v1/samples", params=params, headers=auth_headers),
        client.get(
            "/api/v1/export.csv",
            params={**params, "kind": "samples"},
            headers=auth_headers,
        ),
    ]

    assert all(response.status_code == 200 for response in responses)
    assert all(API_TOKEN not in response.text for response in responses)
    assert all(MODEM_PASSWORD not in response.text for response in responses)


def test_docs_are_generated_and_expose_only_explicit_write_routes(api_client):
    client, _, _ = api_client

    assert client.get("/openapi.json").status_code == 200
    assert client.get("/docs").status_code == 200
    paths = client.get("/openapi.json").json()["paths"]
    assert set(paths) == {
        "/healthz",
        "/api/v1/status",
        "/api/v1/incidents",
        "/api/v1/samples",
        "/api/v1/probes",
        "/api/v1/summary",
        "/api/v1/export.csv",
        "/api/v1/device-information",
        "/api/v1/device-information/acknowledge",
        "/api/v1/reboot",
        "/api/v1/reconnect",
        "/api/v1/traffic",
    }
    for path, path_item in paths.items():
        assert set(path_item) == ({"post"} if path in {
            "/api/v1/reboot", "/api/v1/reconnect", "/api/v1/device-information/acknowledge"
        } else {"get"})

    security_schemes = client.get("/openapi.json").json()["components"]["securitySchemes"]
    assert security_schemes["HTTPBearer"]["type"] == "http"
    assert security_schemes["HTTPBearer"]["scheme"] == "bearer"
    for path in (
        "/api/v1/status",
        "/api/v1/incidents",
        "/api/v1/samples",
        "/api/v1/probes",
        "/api/v1/summary",
        "/api/v1/export.csv",
        "/api/v1/device-information",
        "/api/v1/traffic",
    ):
        assert {"HTTPBearer": []} in paths[path]["get"]["security"]
    for path in ("/api/v1/reboot", "/api/v1/reconnect", "/api/v1/device-information/acknowledge"):
        assert {"HTTPBearer": []} in paths[path]["post"]["security"]
    assert "security" not in paths["/healthz"]["get"]


def test_serving_entrypoint_disables_query_string_access_logging(monkeypatch):
    observed = {}

    def fake_run(app, **kwargs):
        observed["app"] = app
        observed.update(kwargs)

    monkeypatch.setattr(main.uvicorn, "run", fake_run)

    main.run()

    assert observed["app"] is main.app
    assert observed["access_log"] is False
