import asyncio
import csv
import io
import json
from datetime import UTC, datetime, timedelta

import pytest
from huawei_lte_api.exceptions import ResponseErrorNotSupportedException

from huawei_monitor.models import IncidentRecord, ProbeCheck, SampleRecord
from huawei_monitor.monitor import ModemActionInProgress
from huawei_monitor.traffic import WARSAW, TrafficDay, day_bounds

from conftest import API_TOKEN, MODEM_PASSWORD


def test_traffic_endpoint_returns_live_daily_and_monthly_totals(api_client, auth_headers):
    client, database, _ = api_client
    now = datetime.now(UTC)
    today = now.astimezone(WARSAW).date()
    start, _ = day_bounds(today)
    first = max(start, now - timedelta(seconds=50))
    prefix = "monitoring.traffic_statistics."
    for timestamp, download, upload in [(first, 100, 40), (now, 150, 55)]:
        asyncio.run(database.save_sample(SampleRecord(
            timestamp=timestamp, modem_reachable=True,
            metrics={prefix + "TotalDownload": download, prefix + "TotalUpload": upload},
        )))
    if today.day > 1:
        yesterday = (today - timedelta(days=1)).isoformat()
        asyncio.run(database.save_daily_traffic(
            yesterday, TrafficDay(download_bytes=200, upload_bytes=25)
        ))
    assert client.get("/api/v1/traffic").status_code == 401
    response = client.get(
        "/api/v1/traffic",
        params=params(now - timedelta(minutes=5), datetime.now(UTC)),
        headers=auth_headers,
    )
    assert response.status_code == 200
    result = response.json()
    assert result["timezone"] == "Europe/Warsaw"
    assert result["today"]["download_bytes"] == 50
    assert result["today"]["upload_bytes"] == 15
    assert result["today"]["download_partial"] is True
    assert result["month"]["download_bytes"] == (250 if today.day > 1 else 50)
    assert result["points"][-1]["download_bytes"] == 50


def test_traffic_chart_marks_saved_incomplete_day_as_partial(api_client, auth_headers):
    client, database, _ = api_client
    yesterday = datetime.now(WARSAW).date() - timedelta(days=1)
    start, end = day_bounds(yesterday)
    prefix = "monitoring.traffic_statistics."
    for timestamp, amount in [(start - timedelta(seconds=30), 100), (start + timedelta(seconds=30), 110)]:
        asyncio.run(database.save_sample(SampleRecord(
            timestamp=timestamp, modem_reachable=True,
            metrics={prefix + "TotalDownload": amount, prefix + "TotalUpload": amount},
        )))
    asyncio.run(database.save_daily_traffic(
        yesterday.isoformat(), TrafficDay(
            download_bytes=10, upload_bytes=10, download_partial=True, upload_partial=True,
        )
    ))
    response = client.get(
        "/api/v1/traffic", params=params(start, end - timedelta(seconds=1)),
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["points"][-1]["download_partial"] is True
    assert response.json()["points"][-1]["upload_partial"] is True


def test_device_information_and_reboot_require_authorization_and_reject_cross_origin(
    api_client, auth_headers
):
    client, database, monitor = api_client
    asyncio.run(database.save_device_information(
        datetime.now(UTC), {"DeviceName": "H352", "SoftwareVersion": "1"}
    ))
    assert client.get("/api/v1/device-information").status_code == 401
    response = client.get("/api/v1/device-information", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["values"]["DeviceName"] == "H352"

    calls = []

    async def reboot():
        calls.append(True)

    monitor.reboot = reboot
    assert client.post("/api/v1/reboot").status_code == 401
    assert client.post(
        "/api/v1/reboot", headers={**auth_headers, "Origin": "https://evil.example"}
    ).status_code == 403
    assert calls == []
    assert client.post("/api/v1/reboot", headers=auth_headers).status_code == 202
    assert calls == [True]


def test_outage_warning_requires_two_fresh_failed_probe_cycles(api_client, auth_headers):
    client, database, _ = api_client
    now = datetime.now(UTC)
    for offset in (15, 0):
        for index in (1, 2):
            asyncio.run(database.save_probe(ProbeCheck(
                timestamp=now - timedelta(seconds=offset),
                name=f"probe-{index}.example", probe_name=f"probe-{index}", success=False,
            )))
    assert client.get("/api/v1/status", headers=auth_headers).json()["outage_warning"] is True
    for index in (1, 2):
        asyncio.run(database.save_probe(ProbeCheck(
            timestamp=now + timedelta(seconds=1),
            name=f"probe-{index}.example", probe_name=f"probe-{index}", success=index == 1,
        )))
    assert client.get("/api/v1/status", headers=auth_headers).json()["outage_warning"] is False


def test_stale_or_incomplete_probe_cycles_do_not_trigger_warning(api_client, auth_headers):
    client, database, _ = api_client
    now = datetime.now(UTC)
    for offset in (120, 105):
        for index in (1, 2):
            asyncio.run(database.save_probe(ProbeCheck(
                timestamp=now - timedelta(seconds=offset),
                name=f"probe-{index}.example", probe_name=f"probe-{index}", success=False,
            )))
    assert client.get("/api/v1/status", headers=auth_headers).json()["outage_warning"] is False
    asyncio.run(database.save_probe(ProbeCheck(
        timestamp=now, name="probe-1.example", probe_name="probe-1", success=False,
    )))
    assert client.get("/api/v1/status", headers=auth_headers).json()["outage_warning"] is False


def test_reboot_failure_is_explicit_and_sanitized(api_client, auth_headers):
    client, _, monitor = api_client

    async def reboot():
        raise ValueError(f"private response {MODEM_PASSWORD}")

    monitor.reboot = reboot
    response = client.post("/api/v1/reboot", headers=auth_headers)
    assert response.status_code == 502
    assert MODEM_PASSWORD not in response.text


def test_reconnect_requires_auth_and_same_origin_and_reports_acceptance(api_client, auth_headers):
    client, _, monitor = api_client
    calls = []

    async def reconnect():
        calls.append(True)

    monitor.reconnect = reconnect
    assert client.post("/api/v1/reconnect").status_code == 401
    assert client.post(
        "/api/v1/reconnect", headers={**auth_headers, "Origin": "https://evil.example"}
    ).status_code == 403
    assert calls == []
    response = client.post("/api/v1/reconnect", headers=auth_headers)
    assert response.status_code == 202
    assert response.json() == {"status": "accepted"}
    assert calls == [True]


def test_reconnect_failure_is_explicit_and_sanitized(api_client, auth_headers):
    client, _, monitor = api_client

    async def reconnect():
        raise ValueError(f"private response {MODEM_PASSWORD}")

    monitor.reconnect = reconnect
    response = client.post("/api/v1/reconnect", headers=auth_headers)
    assert response.status_code == 502
    assert MODEM_PASSWORD not in response.text


@pytest.mark.parametrize(
    ("error", "status"),
    [(ResponseErrorNotSupportedException("unsupported", 100002), 501),
     (ModemActionInProgress("already in progress"), 409)],
)
def test_reconnect_reports_unsupported_and_busy(api_client, auth_headers, error, status):
    client, _, monitor = api_client

    async def reconnect():
        raise error

    monitor.reconnect = reconnect
    assert client.post("/api/v1/reconnect", headers=auth_headers).status_code == status


def test_acknowledgement_clears_device_changes(api_client, auth_headers):
    client, database, _ = api_client
    now = datetime.now(UTC)
    asyncio.run(database.save_device_information(now, {"SoftwareVersion": "1"}))
    asyncio.run(database.save_device_information(now + timedelta(seconds=1), {"SoftwareVersion": "2"}))
    revision = client.get("/api/v1/device-information", headers=auth_headers).json()["revision"]
    assert client.post("/api/v1/device-information/acknowledge", json={"revision": revision}).status_code == 401
    assert client.post(
        "/api/v1/device-information/acknowledge", headers=auth_headers, json={"revision": revision}
    ).status_code == 204
    assert client.get("/api/v1/device-information", headers=auth_headers).json()["changed"] == []


def test_acknowledgement_does_not_clear_new_changes_not_seen_by_user(api_client, auth_headers):
    client, database, _ = api_client
    now = datetime.now(UTC)
    asyncio.run(database.save_device_information(now, {"SoftwareVersion": "1"}))
    asyncio.run(database.save_device_information(now, {"SoftwareVersion": "2"}))
    revision = client.get("/api/v1/device-information", headers=auth_headers).json()["revision"]
    asyncio.run(database.save_device_information(now, {"SoftwareVersion": "3"}))
    response = client.post(
        "/api/v1/device-information/acknowledge", headers=auth_headers, json={"revision": revision}
    )
    assert response.status_code == 409
    info = client.get("/api/v1/device-information", headers=auth_headers).json()
    assert info["values"]["SoftwareVersion"] == "3"
    assert info["changed"] == ["SoftwareVersion"]


def bounds():
    end = datetime.now(UTC).replace(microsecond=0)
    return end - timedelta(hours=1), end


def params(start, end, **extra):
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        **extra,
    }


def test_samples_filter_fields_and_paginate(api_client, auth_headers):
    client, database, _ = api_client
    start, end = bounds()
    records = [
        SampleRecord(
            timestamp=start + timedelta(minutes=index),
            modem_reachable=index != 1,
            metrics={
                "device.signal.rsrp": -80 - index,
                "device.signal.cell_name": f"cell-{index}",
            },
        )
        for index in range(3)
    ]
    for record in records:
        asyncio.run(database.save_sample(record))

    response = client.get(
        "/api/v1/samples",
        params=params(
            start,
            end,
            fields="device.signal.rsrp",
            limit=1,
            offset=1,
        ),
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {
                "timestamp": records[1].timestamp.isoformat().replace("+00:00", "Z"),
                "modem_reachable": False,
                "metrics": {"device.signal.rsrp": -81},
            }
        ],
        "limit": 1,
        "offset": 1,
    }


def test_samples_filter_traffic_statistics_rate_fields(api_client, auth_headers):
    client, database, _ = api_client
    start, end = bounds()
    sample = SampleRecord(
        timestamp=start + timedelta(minutes=1),
        modem_reachable=True,
        metrics={
            "monitoring.traffic_statistics.CurrentDownloadRate": "125",
            "monitoring.traffic_statistics.CurrentUploadRate": "8",
            "monitoring.status.CurrentConnectTime": 120,
        },
    )
    asyncio.run(database.save_sample(sample))

    response = client.get(
        "/api/v1/samples",
        params=params(
            start,
            end,
            fields=(
                "monitoring.traffic_statistics.CurrentDownloadRate,"
                "monitoring.traffic_statistics.CurrentUploadRate"
            ),
        ),
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json()["items"][0]["metrics"] == {
        "monitoring.traffic_statistics.CurrentDownloadRate": "125",
        "monitoring.traffic_statistics.CurrentUploadRate": "8",
    }


def test_probes_require_auth_and_filter_range_and_page(api_client, auth_headers):
    client, database, _ = api_client
    start, end = bounds()
    records = [
        ProbeCheck(timestamp=start - timedelta(seconds=1), name="outside", success=True),
        ProbeCheck(timestamp=start + timedelta(minutes=1), name="probe-a", success=True),
        ProbeCheck(timestamp=start + timedelta(minutes=2), name="probe-b", probe_name="probe-2", success=False, error="secret detail"),
        ProbeCheck(timestamp=end + timedelta(seconds=1), name="outside", success=True),
    ]
    for record in records:
        asyncio.run(database.save_probe(record))

    query = params(start, end, limit=1, offset=1)
    assert client.get("/api/v1/probes", params=query).status_code == 401
    assert client.get("/api/v1/probes", params=query, headers={"Authorization": "Bearer wrong"}).status_code == 401
    response = client.get("/api/v1/probes", params=query, headers=auth_headers)
    assert response.status_code == 200
    assert response.json() == {
        "items": [{
            "timestamp": records[2].timestamp.isoformat().replace("+00:00", "Z"),
            "name": "probe-b",
            "probe_name": "probe-2",
            "success": False,
            "error": "probe failed",
        }],
        "limit": 1,
        "offset": 1,
    }


def test_probes_validate_bounds_pagination_and_sanitize_inputs(api_client, auth_headers):
    client, _, _ = api_client
    now = datetime.now(UTC).replace(microsecond=0)
    for query in (
        params(now - timedelta(days=91), now),
        params(now - timedelta(hours=1), now + timedelta(hours=1)),
        params(now - timedelta(hours=1), now, limit=1001),
        {"start": API_TOKEN, "end": MODEM_PASSWORD},
    ):
        response = client.get("/api/v1/probes", params=query, headers=auth_headers)
        assert response.status_code == 422
        assert API_TOKEN not in response.text
        assert MODEM_PASSWORD not in response.text


def test_probe_names_never_echo_configured_credentials(api_client, auth_headers):
    client, database, _ = api_client
    start, end = bounds()
    asyncio.run(database.save_probe(ProbeCheck(
        timestamp=start + timedelta(minutes=1),
        name=f"host-{API_TOKEN}-{MODEM_PASSWORD}",
        success=False,
        error="sensitive detail",
    )))
    response = client.get("/api/v1/probes", params=params(start, end), headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["items"][0]["name"] == "[redacted]"
    assert API_TOKEN not in response.text
    assert MODEM_PASSWORD not in response.text


def test_incidents_overlapping_range_include_recovery_and_open_outages(api_client, auth_headers):
    client, database, _ = api_client
    start, end = bounds()
    before = start - timedelta(minutes=10)
    recovered = start + timedelta(minutes=5)
    included = asyncio.run(database.open_incident(IncidentRecord(
        started_at=before, recovered_at=recovered, incident_type="internet",
    )))
    opened = asyncio.run(database.open_incident(IncidentRecord(
        started_at=before, incident_type="modem",
    )))
    asyncio.run(database.open_incident(IncidentRecord(
        started_at=before, recovered_at=start - timedelta(seconds=1), incident_type="old",
    )))
    response = client.get("/api/v1/incidents", params=params(start, end), headers=auth_headers)
    assert response.status_code == 200
    assert [item["id"] for item in response.json()["items"]] == [included, opened]
    assert response.json()["items"][0]["recovered_at"] == recovered.isoformat().replace("+00:00", "Z")
    assert client.get("/api/v1/summary", params=params(start, end), headers=auth_headers).json()["incident_count"] == 2


@pytest.mark.parametrize(
    "query",
    [
        {"start": "not-a-date", "end": "2026-01-01T00:00:00Z"},
        {"start": "2026-01-01T00:00:00", "end": "2026-01-02T00:00:00Z"},
        {"start": "2026-01-02T00:00:00Z", "end": "2026-01-01T00:00:00Z"},
    ],
)
def test_sample_date_bounds_must_be_valid_ordered_utc(api_client, auth_headers, query):
    client, _, _ = api_client

    response = client.get(
        "/api/v1/samples",
        params={**query, "limit": 10, "offset": 0},
        headers=auth_headers,
    )

    assert response.status_code == 422


def test_validation_errors_do_not_echo_secret_query_inputs(api_client, auth_headers):
    client, _, _ = api_client

    response = client.get(
        "/api/v1/samples",
        params={"start": API_TOKEN, "end": MODEM_PASSWORD},
        headers=auth_headers,
    )

    assert response.status_code == 422
    assert API_TOKEN not in response.text
    assert MODEM_PASSWORD not in response.text


def test_read_routes_reject_out_of_retention_and_future_bounds(api_client, auth_headers):
    client, _, _ = api_client
    now = datetime.now(UTC).replace(microsecond=0)
    too_old = now - timedelta(days=91)
    future = now + timedelta(hours=1)

    old_response = client.get(
        "/api/v1/summary",
        params=params(too_old, too_old + timedelta(minutes=1)),
        headers=auth_headers,
    )
    future_response = client.get(
        "/api/v1/summary",
        params=params(now, future),
        headers=auth_headers,
    )

    assert old_response.status_code == 422
    assert future_response.status_code == 422


def test_samples_reject_unknown_fields_and_page_sizes_above_1000(api_client, auth_headers):
    client, _, _ = api_client
    start, end = bounds()

    unknown_field = client.get(
        "/api/v1/samples",
        params=params(start, end, fields="private.password"),
        headers=auth_headers,
    )
    oversized_page = client.get(
        "/api/v1/samples",
        params=params(start, end, limit=1001),
        headers=auth_headers,
    )

    assert unknown_field.status_code == 422
    assert oversized_page.status_code == 422


def test_incidents_are_filtered_paginated_and_typed(api_client, auth_headers):
    client, database, _ = api_client
    start, end = bounds()
    records = [
        IncidentRecord(
            started_at=start + timedelta(minutes=index),
            incident_type="internet",
        )
        for index in range(3)
    ]
    ids = [asyncio.run(database.open_incident(record)) for record in records]

    response = client.get(
        "/api/v1/incidents",
        params=params(start, end, limit=1, offset=2),
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {
                "id": ids[2],
                "started_at": records[2].started_at.isoformat().replace("+00:00", "Z"),
                "recovered_at": None,
                "incident_type": "internet",
            }
        ],
        "limit": 1,
        "offset": 2,
    }


def test_summary_counts_only_records_inside_range(api_client, auth_headers):
    client, database, _ = api_client
    start, end = bounds()
    sample = SampleRecord(
        timestamp=start + timedelta(minutes=3),
        modem_reachable=True,
        metrics={},
    )
    probe = ProbeCheck(
        timestamp=start + timedelta(minutes=4),
        name="probe-a",
        success=True,
    )
    incident = IncidentRecord(
        started_at=start + timedelta(minutes=5),
        incident_type="internet",
    )
    asyncio.run(database.save_sample(sample))
    asyncio.run(database.save_probe(probe))
    asyncio.run(database.open_incident(incident))

    response = client.get(
        "/api/v1/summary",
        params=params(start, end),
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json() == {
        "sample_count": 1,
        "probe_count": 1,
        "incident_count": 1,
        "open_incident_count": 1,
    }


def test_csv_exports_only_selected_metrics_and_escapes_cells(api_client, auth_headers):
    client, database, _ = api_client
    start, end = bounds()
    sample = SampleRecord(
        timestamp=start + timedelta(minutes=1),
        modem_reachable=True,
        metrics={
            "device.signal.rsrp": -81,
            "device.signal.cell_name": 'cell, "west"',
        },
    )
    incident = IncidentRecord(
        started_at=start + timedelta(minutes=2),
        incident_type='internet, "recovered"',
    )
    asyncio.run(database.save_sample(sample))
    asyncio.run(database.open_incident(incident))

    samples_response = client.get(
        "/api/v1/export.csv",
        params=params(start, end, kind="samples", fields="device.signal.cell_name"),
        headers=auth_headers,
    )
    incidents_response = client.get(
        "/api/v1/export.csv",
        params=params(start, end, kind="incidents"),
        headers=auth_headers,
    )
    sample_rows = list(csv.DictReader(io.StringIO(samples_response.text)))
    incident_rows = list(csv.DictReader(io.StringIO(incidents_response.text)))

    assert samples_response.status_code == 200
    assert samples_response.headers["content-type"].startswith("text/csv")
    assert sample_rows == [
        {
            "timestamp": sample.timestamp.isoformat(),
            "modem_reachable": "True",
            "metrics": '{"device.signal.cell_name": "cell, \\"west\\""}',
        }
    ]
    assert "rsrp" not in samples_response.text
    assert incident_rows[0]["incident_type"] == 'internet, "recovered"'


def test_incident_csv_includes_preceding_samples_and_failed_start_cycle(api_client, auth_headers):
    client, database, _ = api_client
    started = datetime.now(UTC) - timedelta(minutes=5)
    sample_times = [started - timedelta(minutes=n) for n in (4, 3, 2, 1)]
    for index, timestamp in enumerate(sample_times):
        asyncio.run(database.save_sample(SampleRecord(
            timestamp=timestamp, modem_reachable=True,
            metrics={
                "device.signal.rsrp": -90 + index,
                "device.signal.password": MODEM_PASSWORD,
            },
        )))
    asyncio.run(database.save_sample(SampleRecord(
        timestamp=started, modem_reachable=False, metrics={"device.signal.rsrp": -120}
    )))
    for name in ("probe-1", "probe-2"):
        asyncio.run(database.save_probe(ProbeCheck(
            timestamp=started, name=f"{name}.example", probe_name=name,
            success=False, error="private details",
        )))
    asyncio.run(database.save_probe(ProbeCheck(
        timestamp=started + timedelta(seconds=15), name="later.example", success=False,
    )))
    asyncio.run(database.open_incident(IncidentRecord(
        started_at=started, incident_type="internet",
    )))
    response = client.get(
        "/api/v1/export.csv",
        params=params(started - timedelta(seconds=30), started + timedelta(minutes=1), kind="incidents"),
        headers=auth_headers,
    )
    assert response.status_code == 200
    row = list(csv.DictReader(io.StringIO(response.text)))[0]
    samples = json.loads(row["preceding_samples"])
    assert [sample["timestamp"] for sample in samples] == [
        timestamp.isoformat() for timestamp in sample_times[-3:]
    ]
    assert [sample["metrics"]["device.signal.rsrp"] for sample in samples] == [-89, -88, -87]
    assert all(sample["modem_reachable"] is True for sample in samples)
    assert MODEM_PASSWORD not in response.text
    probes = json.loads(row["failed_probes"])
    assert [probe["probe_name"] for probe in probes] == ["probe-1", "probe-2"]
    assert all(probe["timestamp"] == started.isoformat() for probe in probes)
    assert all(probe["success"] is False and probe["error"] == "probe failed" for probe in probes)


def test_incident_csv_handles_missing_context_for_each_incident(api_client, auth_headers):
    client, database, _ = api_client
    started = datetime.now(UTC) - timedelta(minutes=5)
    asyncio.run(database.open_incident(IncidentRecord(started_at=started, incident_type="internet")))
    asyncio.run(database.open_incident(IncidentRecord(
        started_at=started + timedelta(minutes=1), incident_type="internet",
    )))
    response = client.get(
        "/api/v1/export.csv",
        params=params(started - timedelta(minutes=1), started + timedelta(minutes=2), kind="incidents"),
        headers=auth_headers,
    )
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert len(rows) == 2
    assert all(json.loads(row["preceding_samples"]) == [] for row in rows)
    assert all(json.loads(row["failed_probes"]) == [] for row in rows)


def test_incident_csv_selects_context_for_each_incident(api_client, auth_headers):
    client, database, _ = api_client
    first = datetime.now(UTC) - timedelta(minutes=5)
    second = first + timedelta(minutes=2)
    for timestamp, value in (
        (first - timedelta(seconds=30), -80),
        (second - timedelta(seconds=30), -100),
    ):
        asyncio.run(database.save_sample(SampleRecord(
            timestamp=timestamp, modem_reachable=True,
            metrics={"device.signal.rsrp": value},
        )))
    for started in (first, second):
        asyncio.run(database.open_incident(IncidentRecord(
            started_at=started, incident_type="internet",
        )))
    response = client.get(
        "/api/v1/export.csv",
        params=params(first - timedelta(minutes=1), second + timedelta(minutes=1), kind="incidents"),
        headers=auth_headers,
    )
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert [
        [sample["metrics"]["device.signal.rsrp"] for sample in json.loads(row["preceding_samples"])]
        for row in rows
    ] == [[-80], [-80, -100]]


def test_incident_csv_does_not_expose_context_beyond_retention(api_client, auth_headers):
    client, database, _ = api_client
    now = datetime.now(UTC)
    started = now - timedelta(days=90, seconds=30)
    asyncio.run(database.save_sample(SampleRecord(
        timestamp=started - timedelta(minutes=1), modem_reachable=True,
        metrics={"device.signal.rsrp": -90},
    )))
    asyncio.run(database.save_probe(ProbeCheck(
        timestamp=started, name="probe.example", success=False,
    )))
    asyncio.run(database.open_incident(IncidentRecord(
        started_at=started, incident_type="internet",
    )))
    response = client.get(
        "/api/v1/export.csv",
        params=params(now - timedelta(days=90) + timedelta(seconds=5), now, kind="incidents"),
        headers=auth_headers,
    )
    assert response.status_code == 200
    row = list(csv.DictReader(io.StringIO(response.text)))[0]
    assert json.loads(row["preceding_samples"]) == []
    assert json.loads(row["failed_probes"]) == []


def test_all_read_routes_leave_persisted_data_unchanged(api_client, auth_headers):
    client, database, _ = api_client
    start, end = bounds()
    sample = SampleRecord(
        timestamp=start + timedelta(minutes=1),
        modem_reachable=True,
        metrics={"device.signal.rsrp": -82},
    )
    asyncio.run(database.save_sample(sample))
    asyncio.run(database.save_probe(ProbeCheck(
        timestamp=sample.timestamp,
        name="probe-a",
        success=True,
    )))
    asyncio.run(database.open_incident(
        IncidentRecord(started_at=sample.timestamp, incident_type="internet")
    ))

    before = (
        len(asyncio.run(database.query_samples(start, end, 1000, 0))),
        len(asyncio.run(database.query_probes(start, end, 1000, 0))),
        len(asyncio.run(database.query_incidents(start, end, 1000, 0))),
    )
    for path in (
        "/api/v1/status",
        "/api/v1/samples",
        "/api/v1/probes",
        "/api/v1/incidents",
        "/api/v1/summary",
        "/api/v1/export.csv",
    ):
        client.get(
            path,
            params=params(start, end, kind="samples")
            if path == "/api/v1/export.csv"
            else params(start, end),
            headers=auth_headers,
        )
    after = (
        len(asyncio.run(database.query_samples(start, end, 1000, 0))),
        len(asyncio.run(database.query_probes(start, end, 1000, 0))),
        len(asyncio.run(database.query_incidents(start, end, 1000, 0))),
    )

    assert after == before
