from datetime import UTC, datetime, timedelta

import pytest

from huawei_monitor.models import IncidentRecord, ProbeCheck, SampleRecord


@pytest.fixture
def sample_record() -> SampleRecord:
    return SampleRecord(
        timestamp=datetime.now(UTC).replace(microsecond=0),
        metrics={
            "signal_strength": -82,
            "cell_name": "example-cell",
            "supported": None,
        },
        read_errors={"unsupported_metric": "not supported"},
        modem_reachable=True,
    )


@pytest.fixture
def probe_check() -> ProbeCheck:
    return ProbeCheck(
        timestamp=datetime.now(UTC).replace(microsecond=0),
        name="probe-a",
        success=False,
        error="connection timed out",
    )


@pytest.fixture
def incident_record() -> IncidentRecord:
    return IncidentRecord(
        started_at=datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=5),
        incident_type="internet",
    )
