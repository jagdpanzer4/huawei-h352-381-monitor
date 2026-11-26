from datetime import date, datetime, timedelta

from huawei_monitor.db import Database
from huawei_monitor.models import SampleRecord
from huawei_monitor.traffic import TrafficDay, calculate_traffic, day_bounds


async def load_traffic(
    database: Database, first_day: date, end: datetime, interval_seconds: int
) -> dict[str, TrafficDay]:
    start, _ = day_bounds(first_day)
    start -= timedelta(seconds=2 * interval_seconds)
    samples: list[SampleRecord] = []
    offset = 0
    while True:
        page = await database.query_samples(start, end, limit=1000, offset=offset)
        samples.extend(page)
        if len(page) < 1000:
            break
        offset += len(page)
    return calculate_traffic(samples, interval_seconds)


async def finalize_traffic_day(database: Database, day: date, interval_seconds: int) -> None:
    key = day.isoformat()
    if await database.get_daily_traffic(key, key):
        return
    _, end = day_bounds(day)
    days = await load_traffic(database, day, end - timedelta(microseconds=1), interval_seconds)
    traffic = days.get(key)
    if traffic is None:
        return
    tolerance = timedelta(seconds=2 * interval_seconds)
    for direction in ("download", "upload"):
        last = next(
            (point.timestamp for point in reversed(traffic.points)
             if getattr(point, f"{direction}_bytes") is not None),
            None,
        )
        if last is None or end - last > tolerance:
            setattr(traffic, f"{direction}_partial", True)
    await database.save_daily_traffic(key, traffic)
