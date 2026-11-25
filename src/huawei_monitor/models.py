from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    return value.astimezone(UTC)


class UTCModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator(
        "timestamp",
        "started_at",
        "recovered_at",
        "checked_at",
        mode="after",
        check_fields=False,
    )
    @classmethod
    def normalize_timestamps(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return value
        return _utc_datetime(value)


class ModemSnapshot(UTCModel):
    timestamp: datetime
    metrics: dict[str, str | int | float | bool | None]
    read_errors: dict[str, str] = Field(default_factory=dict)


class ProbeCheck(UTCModel):
    timestamp: datetime
    name: str
    success: bool
    error: str | None = None


class SampleRecord(UTCModel):
    timestamp: datetime
    metrics: dict[str, str | int | float | bool | None]
    read_errors: dict[str, str] = Field(default_factory=dict)
    modem_reachable: bool


class IncidentRecord(UTCModel):
    id: int | None = None
    started_at: datetime
    recovered_at: datetime | None = None
    incident_type: str


class IncidentTransition(UTCModel):
    opened: bool
    incident_id: int
    timestamp: datetime
