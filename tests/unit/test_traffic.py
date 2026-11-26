from datetime import UTC, datetime, timedelta

from huawei_monitor.models import SampleRecord
from huawei_monitor.traffic import calculate_traffic


def sample(timestamp: str, download: object, upload: object) -> SampleRecord:
    metrics = {}
    if download is not None:
        metrics["monitoring.traffic_statistics.TotalDownload"] = download
    if upload is not None:
        metrics["monitoring.traffic_statistics.TotalUpload"] = upload
    return SampleRecord(timestamp=datetime.fromisoformat(timestamp), metrics=metrics, modem_reachable=True)


def test_daily_volume_uses_warsaw_midnight_and_counter_deltas() -> None:
    samples = [
        sample("2026-11-25T22:59:30+00:00", "100", "50"),
        sample("2026-11-25T23:00:30+00:00", "120", "60"),
        sample("2026-11-25T23:01:30+00:00", "150", "65"),
    ]
    days = calculate_traffic(samples, interval_seconds=60)
    day = days["2026-11-26"]
    assert day.download_bytes == 50
    assert day.upload_bytes == 15
    assert day.download_partial is False
    assert day.upload_partial is False
    assert day.points[-1].download_bytes == 50


def test_missing_baseline_gap_and_counter_reset_mark_data_partial() -> None:
    samples = [
        sample("2026-11-26T12:00:00+00:00", "100", "20"),
        sample("2026-11-26T12:01:00+00:00", "130", "25"),
        sample("2026-11-26T12:10:00+00:00", "20", None),
        sample("2026-11-26T12:11:00+00:00", "25", "40"),
    ]
    day = calculate_traffic(samples, interval_seconds=60)["2026-11-26"]
    assert day.download_bytes == 35
    assert day.upload_bytes == 20
    assert day.download_partial and day.upload_partial
    assert day.points[2].upload_bytes is None


def test_warsaw_day_uses_dst_not_fixed_utc_offset() -> None:
    samples = [
        sample("2026-03-28T22:59:30+00:00", 100, 100),
        sample("2026-03-28T23:00:30+00:00", 110, 110),
        sample("2026-03-29T22:00:30+00:00", 120, 120),
    ]
    days = calculate_traffic(samples, interval_seconds=60)
    assert "2026-03-29" in days
    assert "2026-03-30" in days


def test_traffic_across_long_gap_spanning_midnight_is_not_assigned_to_new_day() -> None:
    samples = [
        sample("2026-11-25T22:00:00+00:00", 100, 100),
        sample("2026-11-25T23:10:00+00:00", 500, 300),
        sample("2026-11-25T23:11:00+00:00", 520, 310),
    ]
    day = calculate_traffic(samples, interval_seconds=60)["2026-11-26"]
    assert day.download_bytes == 20
    assert day.upload_bytes == 10
    assert day.download_partial and day.upload_partial


def test_modem_reboot_with_counter_catchup_marks_partial_and_excludes_unknown_delta() -> None:
    samples = [
        sample("2026-11-26T12:00:00+00:00", 100, 50),
        sample("2026-11-26T12:01:00+00:00", 200, 80),
        sample("2026-11-26T12:02:00+00:00", 210, 85),
    ]
    for row, uptime in zip(samples, ("800", "5", "65")):
        row.metrics["device.information.uptime"] = uptime
    day = calculate_traffic(samples, interval_seconds=60)["2026-11-26"]
    assert day.download_bytes == 10
    assert day.upload_bytes == 5
    assert day.download_partial and day.upload_partial
