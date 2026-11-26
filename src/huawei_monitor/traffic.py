from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from huawei_monitor.models import SampleRecord


WARSAW = ZoneInfo("Europe/Warsaw")
_DOWNLOAD = "monitoring.traffic_statistics.TotalDownload"
_UPLOAD = "monitoring.traffic_statistics.TotalUpload"


@dataclass
class TrafficPoint:
    timestamp: datetime
    download_bytes: int | None
    upload_bytes: int | None
    download_partial: bool
    upload_partial: bool


@dataclass
class TrafficDay:
    download_bytes: int | None = None
    upload_bytes: int | None = None
    download_partial: bool = False
    upload_partial: bool = False
    points: list[TrafficPoint] = field(default_factory=list)


def day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=WARSAW)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=WARSAW)
    return start.astimezone(UTC), end.astimezone(UTC)


def _counter(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    return None


def calculate_traffic(samples: list[SampleRecord], interval_seconds: int) -> dict[str, TrafficDay]:
    if interval_seconds <= 0:
        raise ValueError("interval_seconds must be positive")
    days: dict[str, TrafficDay] = {}
    previous: dict[str, tuple[datetime, int] | None] = {_DOWNLOAD: None, _UPLOAD: None}
    previous_uptime: int | None = None
    tolerance = timedelta(seconds=interval_seconds * 2)

    for sample in sorted(samples, key=lambda row: row.timestamp):
        day_key = sample.timestamp.astimezone(WARSAW).date()
        key = day_key.isoformat()
        start, _ = day_bounds(day_key)
        first = key not in days
        day = days.setdefault(key, TrafficDay())
        uptime = _counter(sample.metrics.get("device.information.uptime"))
        rebooted = uptime is not None and previous_uptime is not None and uptime < previous_uptime
        if uptime is not None:
            previous_uptime = uptime
        values: list[int | None] = []
        for metric, direction in ((_DOWNLOAD, "download"), (_UPLOAD, "upload")):
            current = _counter(sample.metrics.get(metric))
            last = previous[metric]
            count_name = f"{direction}_bytes"
            partial_name = f"{direction}_partial"
            if first and (
                sample.timestamp - start > tolerance
                or last is None
                or start - last[0] > tolerance
            ):
                setattr(day, partial_name, True)
            if current is None:
                setattr(day, partial_name, True)
                values.append(None)
                continue
            if last is None:
                setattr(day, partial_name, True)
                previous[metric] = (sample.timestamp, current)
                values.append(None)
                continue
            gap = sample.timestamp - last[0] > tolerance
            if gap or current < last[1] or rebooted:
                setattr(day, partial_name, True)
            crosses_day_with_gap = gap and last[0].astimezone(WARSAW).date() != day_key
            if current >= last[1] and not crosses_day_with_gap and not rebooted:
                total = getattr(day, count_name)
                total = (total if total is not None else 0) + current - last[1]
                setattr(day, count_name, total)
            previous[metric] = (sample.timestamp, current)
            values.append(getattr(day, count_name))
        day.points.append(TrafficPoint(
            timestamp=sample.timestamp,
            download_bytes=values[0],
            upload_bytes=values[1],
            download_partial=day.download_partial,
            upload_partial=day.upload_partial,
        ))
    return days
