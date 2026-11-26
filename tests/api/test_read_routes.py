import asyncio
import csv
import io
from datetime import UTC, datetime, timedelta

import pytest

from huawei_monitor.models import IncidentRecord, ProbeCheck, SampleRecord

from conftest import API_TOKEN, MODEM_PASSWORD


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
