import asyncio
import csv
import io
import json
import logging
import re
import secrets
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from huawei_lte_api.exceptions import ResponseErrorNotSupportedException
from pydantic import BaseModel, ConfigDict

from huawei_monitor.config import Settings
from huawei_monitor.db import Database
from huawei_monitor.models import IncidentRecord, ProbeCheck, SampleRecord
from huawei_monitor.monitor import ModemActionInProgress, Monitor
from huawei_monitor.traffic import WARSAW, TrafficDay
from huawei_monitor.traffic_service import load_traffic


MetricValue = str | int | float | bool | None
_METRIC_FIELD = re.compile(
    r"(?:device\.information|device\.signal|monitoring\.status|"
    r"monitoring\.traffic_statistics|"
    r"net\.net_mode|net\.current_plmn)(?:\.[A-Za-z0-9_]+)+\Z"
)
_BEARER_AUTH = HTTPBearer(auto_error=False)
_LOGGER = logging.getLogger(__name__)


class APIModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StatusResponse(APIModel):
    modem_reachable: bool | None
    internet_available: bool | None
    last_sample_at: datetime | None
    metrics: dict[str, MetricValue]
    retention_days: int
    sample_interval_seconds: int
    probe_interval_seconds: int
    outage_warning: bool


class DeviceInformationResponse(APIModel):
    values: dict[str, MetricValue]
    changed: list[str]
    read_at: str | None
    revision: int


class DeviceInformationAcknowledgement(APIModel):
    revision: int


class TrafficAmount(APIModel):
    download_bytes: int | None
    upload_bytes: int | None
    download_partial: bool
    upload_partial: bool


class TrafficPointResponse(TrafficAmount):
    timestamp: datetime
    day: str


class TrafficResponse(APIModel):
    timezone: Literal["Europe/Warsaw"]
    today: TrafficAmount
    month: TrafficAmount
    points: list[TrafficPointResponse]


class SampleResponse(APIModel):
    timestamp: datetime
    modem_reachable: bool
    metrics: dict[str, MetricValue]


class SamplesPage(APIModel):
    items: list[SampleResponse]
    limit: int
    offset: int


class ProbeResponse(APIModel):
    timestamp: datetime
    name: str
    probe_name: str | None
    success: bool
    error: str | None


class ProbesPage(APIModel):
    items: list[ProbeResponse]
    limit: int
    offset: int


class IncidentResponse(APIModel):
    id: int | None
    started_at: datetime
    recovered_at: datetime | None
    incident_type: str


class IncidentsPage(APIModel):
    items: list[IncidentResponse]
    limit: int
    offset: int


class SummaryResponse(APIModel):
    sample_count: int
    probe_count: int
    incident_count: int
    open_incident_count: int


class HealthResponse(APIModel):
    status: Literal["healthy", "degraded"]
    collector: Literal["healthy", "degraded"]


def _authenticated_request(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(_BEARER_AUTH)
    ] = None,
) -> None:
    expected = request.app.state.settings.api_token
    supplied = (
        credentials.credentials
        if credentials is not None and credentials.scheme.lower() == "bearer"
        else ""
    )
    if not secrets.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(
            status_code=401,
            detail="Unauthorized",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _validate_bounds(
    start: datetime, end: datetime, retention_days: int
) -> tuple[datetime, datetime]:
    for value in (start, end):
        if value.tzinfo is None or value.utcoffset() != timedelta(0):
            raise HTTPException(
                status_code=422,
                detail="start and end must be UTC ISO-8601 timestamps",
            )
    start = start.astimezone(UTC)
    end = end.astimezone(UTC)
    now = datetime.now(UTC)
    if start >= end:
        raise HTTPException(status_code=422, detail="start must be before end")
    if start < now - timedelta(days=retention_days) or end > now:
        raise HTTPException(
            status_code=422,
            detail="date range must be within the retained period and not in the future",
        )
    return start, end


def _effective_retention_days(request: Request) -> int:
    return min(
        request.app.state.settings.retention_days,
        request.app.state.database.retention_days,
    )


def _parse_fields(fields: str | None) -> set[str] | None:
    if fields is None:
        return None
    requested = [field.strip() for field in fields.split(",")]
    if not requested or len(requested) > 100 or any(not field for field in requested):
        raise HTTPException(status_code=422, detail="invalid metric fields")
    if any(_METRIC_FIELD.fullmatch(field) is None for field in requested):
        raise HTTPException(status_code=422, detail="invalid metric fields")
    return set(requested)


def _safe_text(value: str, settings: Settings) -> str:
    secrets_to_redact = tuple(
        secret for secret in (settings.api_token, settings.modem_password) if secret
    )
    return "[redacted]" if any(secret in value for secret in secrets_to_redact) else value


def _safe_metrics(
    metrics: dict[str, MetricValue], settings: Settings
) -> dict[str, MetricValue]:
    secrets_to_redact = tuple(
        secret for secret in (settings.api_token, settings.modem_password) if secret
    )
    sensitive_names = (
        "password",
        "passphrase",
        "credential",
        "api_token",
        "token",
        "secret",
    )
    return {
        name: value
        for name, value in metrics.items()
        if _METRIC_FIELD.fullmatch(name) is not None
        and not any(sensitive in name.lower() for sensitive in sensitive_names)
        and not any(secret in name for secret in secrets_to_redact)
        and not (
            isinstance(value, str)
            and any(secret in value for secret in secrets_to_redact)
        )
    }


def _sample_response(
    sample: SampleRecord, fields: set[str] | None, settings: Settings
) -> SampleResponse:
    metrics = _safe_metrics(sample.metrics, settings)
    if fields is not None:
        metrics = {name: value for name, value in metrics.items() if name in fields}
    return SampleResponse(
        timestamp=sample.timestamp,
        modem_reachable=sample.modem_reachable,
        metrics=metrics,
    )


def _incident_response(
    incident: IncidentRecord, settings: Settings
) -> IncidentResponse:
    return IncidentResponse(
        id=incident.id,
        started_at=incident.started_at,
        recovered_at=incident.recovered_at,
        incident_type=_safe_text(incident.incident_type, settings),
    )


async def _all_samples(
    database: Database, start: datetime, end: datetime
) -> list[SampleRecord]:
    rows: list[SampleRecord] = []
    offset = 0
    while True:
        page = await database.query_samples(start, end, limit=1000, offset=offset)
        rows.extend(page)
        if len(page) < 1000:
            return rows
        offset += len(page)


async def _all_incidents(
    database: Database, start: datetime, end: datetime
) -> list[IncidentRecord]:
    rows: list[IncidentRecord] = []
    offset = 0
    while True:
        page = await database.query_incidents(start, end, limit=1000, offset=offset)
        rows.extend(page)
        if len(page) < 1000:
            return rows
        offset += len(page)


def _csv_response(
    kind: str,
    rows: list[SampleRecord] | list[IncidentRecord],
    fields: set[str] | None,
    settings: Settings,
    incident_contexts: list[tuple[list[SampleRecord], list[ProbeCheck]]] | None = None,
) -> Response:
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    if kind == "samples":
        writer.writerow(("timestamp", "modem_reachable", "metrics"))
        for sample in rows:
            metrics = _safe_metrics(sample.metrics, settings)
            if fields is not None:
                metrics = {name: value for name, value in metrics.items() if name in fields}
            writer.writerow(
                (
                    sample.timestamp.isoformat(),
                    sample.modem_reachable,
                    json.dumps(metrics, ensure_ascii=False, allow_nan=False, sort_keys=True),
                )
            )
        filename = "samples.csv"
    else:
        if incident_contexts is None:
            raise ValueError("incident context is required for incident export")
        writer.writerow((
            "id", "started_at", "recovered_at", "incident_type",
            "preceding_samples", "failed_probes",
        ))
        for incident, (samples, probes) in zip(rows, incident_contexts, strict=True):
            preceding_samples = [
                {
                    "timestamp": sample.timestamp.isoformat(),
                    "modem_reachable": sample.modem_reachable,
                    "metrics": _safe_metrics(sample.metrics, settings),
                }
                for sample in samples
            ]
            failed_probes = [
                {
                    "timestamp": probe.timestamp.isoformat(),
                    "name": _safe_text(probe.name, settings),
                    "probe_name": (
                        _safe_text(probe.probe_name, settings)
                        if probe.probe_name is not None else None
                    ),
                    "success": probe.success,
                    "error": _safe_text(probe.error, settings) if probe.error else None,
                }
                for probe in probes
            ]
            writer.writerow(
                (
                    incident.id,
                    incident.started_at.isoformat(),
                    incident.recovered_at.isoformat() if incident.recovered_at else "",
                    _safe_text(incident.incident_type, settings),
                    json.dumps(preceding_samples, ensure_ascii=False, allow_nan=False, sort_keys=True),
                    json.dumps(failed_probes, ensure_ascii=False, allow_nan=False, sort_keys=True),
                )
            )
        filename = "incidents.csv"
    return Response(
        content=output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def create_app(
    settings: Settings | None = None,
    database: Database | None = None,
    monitor: Monitor | None = None,
    static_dir: Path | str = Path("frontend/dist"),
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings or Settings()
        app.state.database = database or Database(
            app.state.settings.database_path,
            retention_days=app.state.settings.retention_days,
        )
        app.state.monitor = monitor or Monitor(app.state.settings, app.state.database)
        await app.state.monitor.initialize()
        app.state.monitor_task = asyncio.create_task(app.state.monitor.run())
        try:
            yield
        finally:
            app.state.monitor_task.cancel()
            with suppress(asyncio.CancelledError):
                await app.state.monitor_task

    app = FastAPI(title="Huawei Monitor API", version="1.0.0", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, _error: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"detail": "Invalid request parameters"},
        )

    router = APIRouter()

    @router.get("/healthz", response_model=HealthResponse)
    async def healthz(request: Request) -> HealthResponse:
        monitor_state = request.app.state.monitor.health_state
        task = request.app.state.monitor_task
        collector = "healthy" if monitor_state == "healthy" and not task.done() else "degraded"
        return HealthResponse(status=collector, collector=collector)

    @router.get("/api/v1/status", response_model=StatusResponse)
    async def status(
        request: Request, _: None = Depends(_authenticated_request)
    ) -> StatusResponse:
        sample = await request.app.state.database.get_latest_sample()
        probes: list[ProbeCheck] = await request.app.state.database.get_latest_probes()
        return StatusResponse(
            modem_reachable=sample.modem_reachable if sample else None,
            internet_available=any(probe.success for probe in probes) if probes else None,
            last_sample_at=sample.timestamp if sample else None,
            metrics=_safe_metrics(sample.metrics, request.app.state.settings) if sample else {},
            retention_days=_effective_retention_days(request),
            sample_interval_seconds=request.app.state.settings.sample_interval_seconds,
            probe_interval_seconds=request.app.state.settings.probe_interval_seconds,
            outage_warning=await request.app.state.database.has_recent_probe_outage(
                request.app.state.settings.probe_interval_seconds
            ),
        )

    @router.get("/api/v1/device-information", response_model=DeviceInformationResponse)
    async def device_information(
        request: Request, _: None = Depends(_authenticated_request)
    ) -> DeviceInformationResponse:
        info = await request.app.state.database.get_device_information()
        prefix = "device.information."
        safe = _safe_metrics(
            {prefix + name: value for name, value in info["values"].items()},
            request.app.state.settings,
        )
        values = {key.removeprefix(prefix): value for key, value in safe.items()}
        return DeviceInformationResponse(
            values=values,
            changed=[key for key in info["changed"] if key in values],
            read_at=info["read_at"],
            revision=info["revision"],
        )

    @router.get("/api/v1/traffic", response_model=TrafficResponse)
    async def traffic(
        request: Request,
        start: datetime,
        end: datetime,
        _: None = Depends(_authenticated_request),
    ) -> TrafficResponse:
        start, end = _validate_bounds(start, end, _effective_retention_days(request))
        database = request.app.state.database
        interval = request.app.state.settings.sample_interval_seconds
        days = await load_traffic(database, start.astimezone(WARSAW).date(), end, interval)
        recorded_days = {
            record["day"]: record for record in await database.get_daily_traffic(
                start.astimezone(WARSAW).date().isoformat(),
                end.astimezone(WARSAW).date().isoformat(),
            )
        }
        points = [
            TrafficPointResponse(
                timestamp=point.timestamp, day=day,
                download_bytes=point.download_bytes, upload_bytes=point.upload_bytes,
                download_partial=point.download_partial or (
                    day in recorded_days and recorded_days[day]["download_partial"]
                ),
                upload_partial=point.upload_partial or (
                    day in recorded_days and recorded_days[day]["upload_partial"]
                ),
            )
            for day, traffic_day in days.items()
            for point in traffic_day.points
            if start <= point.timestamp <= end
        ]
        now = datetime.now(UTC)
        today_date = now.astimezone(WARSAW).date()
        current_days = await load_traffic(database, today_date, now, interval)
        current = current_days.get(today_date.isoformat(), TrafficDay(
            download_partial=True, upload_partial=True,
        ))
        tolerance = timedelta(seconds=2 * interval)
        for direction in ("download", "upload"):
            last = next(
                (point.timestamp for point in reversed(current.points)
                 if getattr(point, f"{direction}_bytes") is not None),
                None,
            )
            if last is None or now - last > tolerance:
                setattr(current, f"{direction}_partial", True)
        today = TrafficAmount(
            download_bytes=current.download_bytes, upload_bytes=current.upload_bytes,
            download_partial=current.download_partial, upload_partial=current.upload_partial,
        )
        month_start = today_date.replace(day=1)
        yesterday = today_date - timedelta(days=1)
        records = (
            await database.get_daily_traffic(month_start.isoformat(), yesterday.isoformat())
            if yesterday >= month_start else []
        )
        missing_days = len(records) != (today_date - month_start).days
        totals: dict[str, int | bool | None] = {}
        for direction in ("download", "upload"):
            values = [record[f"{direction}_bytes"] for record in records]
            values.append(getattr(today, f"{direction}_bytes"))
            known = [value for value in values if value is not None]
            totals[f"{direction}_bytes"] = sum(known) if known else None
            totals[f"{direction}_partial"] = (
                missing_days or any(value is None for value in values)
                or any(record[f"{direction}_partial"] for record in records)
                or getattr(today, f"{direction}_partial")
            )
        return TrafficResponse(
            timezone="Europe/Warsaw", today=today, month=TrafficAmount(**totals), points=points,
        )

    def require_same_origin(request: Request) -> None:
        origin = request.headers.get("origin")
        if (
            request.headers.get("sec-fetch-site") == "cross-site"
            or (origin is not None and origin.rstrip("/") != str(request.base_url).rstrip("/"))
        ):
            raise HTTPException(status_code=403, detail="Cross-origin action denied")

    @router.post("/api/v1/device-information/acknowledge", status_code=204)
    async def acknowledge_device_information(
        request: Request, acknowledgement: DeviceInformationAcknowledgement,
        _: None = Depends(_authenticated_request)
    ) -> Response:
        require_same_origin(request)
        if not await request.app.state.database.acknowledge_device_information(acknowledgement.revision):
            raise HTTPException(status_code=409, detail="Device information changed; refresh before acknowledging")
        return Response(status_code=204)

    @router.post("/api/v1/reboot", status_code=202)
    async def reboot(
        request: Request, _: None = Depends(_authenticated_request)
    ) -> Response:
        require_same_origin(request)
        try:
            await request.app.state.monitor.reboot()
        except Exception:
            _LOGGER.error("Modem reboot request failed")
            raise HTTPException(status_code=502, detail="Modem reboot request failed") from None
        return Response(status_code=202)

    @router.post("/api/v1/reconnect", status_code=202)
    async def reconnect(
        request: Request, _: None = Depends(_authenticated_request)
    ) -> dict[str, str]:
        require_same_origin(request)
        try:
            await request.app.state.monitor.reconnect()
        except ModemActionInProgress:
            raise HTTPException(status_code=409, detail="A modem action is already in progress") from None
        except ResponseErrorNotSupportedException:
            raise HTTPException(status_code=501, detail="Modem reconnect is not supported") from None
        except Exception:
            _LOGGER.error("Modem reconnect request failed")
            raise HTTPException(status_code=502, detail="Modem reconnect request failed") from None
        return {"status": "accepted"}

    @router.get("/api/v1/incidents", response_model=IncidentsPage)
    async def incidents(
        request: Request,
        start: datetime,
        end: datetime,
        limit: Annotated[int, Query(ge=1, le=1000)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
        _: None = Depends(_authenticated_request),
    ) -> IncidentsPage:
        start, end = _validate_bounds(
            start, end, _effective_retention_days(request)
        )
        rows = await request.app.state.database.query_incidents(start, end, limit, offset)
        return IncidentsPage(
            items=[
                _incident_response(incident, request.app.state.settings)
                for incident in rows
            ],
            limit=limit,
            offset=offset,
        )

    @router.get("/api/v1/samples", response_model=SamplesPage)
    async def samples(
        request: Request,
        start: datetime,
        end: datetime,
        fields: str | None = None,
        limit: Annotated[int, Query(ge=1, le=1000)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
        _: None = Depends(_authenticated_request),
    ) -> SamplesPage:
        start, end = _validate_bounds(
            start, end, _effective_retention_days(request)
        )
        selected_fields = _parse_fields(fields)
        rows = await request.app.state.database.query_samples(start, end, limit, offset)
        return SamplesPage(
            items=[
                _sample_response(sample, selected_fields, request.app.state.settings)
                for sample in rows
            ],
            limit=limit,
            offset=offset,
        )

    @router.get("/api/v1/probes", response_model=ProbesPage)
    async def probes(
        request: Request,
        start: datetime,
        end: datetime,
        limit: Annotated[int, Query(ge=1, le=1000)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
        _: None = Depends(_authenticated_request),
    ) -> ProbesPage:
        start, end = _validate_bounds(
            start, end, _effective_retention_days(request)
        )
        rows = await request.app.state.database.query_probes(start, end, limit, offset)
        return ProbesPage(
            items=[
                ProbeResponse(
                    timestamp=row.timestamp,
                    name=_safe_text(row.name, request.app.state.settings),
                    probe_name=_safe_text(row.probe_name, request.app.state.settings)
                    if row.probe_name is not None
                    else None,
                    success=row.success,
                    error=_safe_text(row.error, request.app.state.settings)
                    if row.error is not None
                    else None,
                )
                for row in rows
            ],
            limit=limit,
            offset=offset,
        )

    @router.get("/api/v1/summary", response_model=SummaryResponse)
    async def summary(
        request: Request,
        start: datetime,
        end: datetime,
        _: None = Depends(_authenticated_request),
    ) -> SummaryResponse:
        start, end = _validate_bounds(
            start, end, _effective_retention_days(request)
        )
        return SummaryResponse(
            **await request.app.state.database.query_summary(start, end)
        )

    @router.get("/api/v1/export.csv")
    async def export_csv(
        request: Request,
        start: datetime,
        end: datetime,
        kind: Literal["samples", "incidents"],
        fields: str | None = None,
        _: None = Depends(_authenticated_request),
    ) -> Response:
        start, end = _validate_bounds(
            start, end, _effective_retention_days(request)
        )
        selected_fields = _parse_fields(fields) if kind == "samples" else None
        if kind == "samples":
            rows = await _all_samples(request.app.state.database, start, end)
            contexts = None
        else:
            rows = await _all_incidents(request.app.state.database, start, end)
            contexts = await request.app.state.database.get_incident_contexts(
                rows, datetime.now(UTC) - timedelta(days=_effective_retention_days(request))
            )
        return _csv_response(
            kind, rows, selected_fields, request.app.state.settings, contexts
        )

    app.include_router(router, dependencies=[])
    if Path(static_dir).is_dir():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="dashboard")
    return app
