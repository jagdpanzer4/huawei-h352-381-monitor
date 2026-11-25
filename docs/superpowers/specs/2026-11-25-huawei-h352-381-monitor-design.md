# Huawei H352-381 Stability Monitor

Date: 2026-11-25

## Purpose

Build a self-contained tool for diagnosing recurring internet outages on a
Huawei H352-381 5G CPE. The tool must continue collecting local modem data
when the carrier connection is down and Home Assistant is unavailable.

## Goals

- Periodically collect modem status and radio/network metrics available from
  the H352-381 local interface.
- Independently record whether the modem's local interface and the public
  internet are reachable, so an incident can be attributed to the modem,
  carrier connection, or monitoring path.
- Preserve measurements around outage start and recovery for later analysis.
- Provide a readable local dashboard with time-series charts and incident
  markers.
- Provide a documented, read-only API that a user-configured AI agent can
  query on demand.
- Run as a Docker container on a NAS without depending on Home Assistant.

## Non-goals

- Automatically restart, reconnect, or reconfigure the modem.
- Require Home Assistant for collection or availability.
- Send collected telemetry to an external service or AI model.
- Claim a root cause automatically; the tool provides evidence for diagnosis.

## Runtime and data flow

The application is a Python/FastAPI service packaged as a Docker image, with a
background collector, a local SQLite database, and a browser dashboard. A
sample Docker Compose configuration will document deployment on a NAS that can
reach the modem's LAN address.

The collector uses a modem adapter to authenticate to and read the modem's
local interface. The existing Home Assistant integration named "Huawei LTE"
is a reference for available data and protocol behavior, not a runtime
dependency. The implementation must verify the H352-381 and its firmware
against the available local interface before relying on any endpoint or
third-party client library. Unsupported fields are reported as unavailable;
failed reads are recorded as errors and are never represented as valid or
zero-valued measurements.

All records are timestamped in UTC and displayed in the user's local time.
The default retention period is 90 days. The local database is the source of
truth for the dashboard and API.

## Collection and incident detection

- Collect modem metrics every 60 seconds.
- Run two configurable, independent internet reachability probes every 15
  seconds and record their results separately. Mark an internet outage after
  both probes fail on three consecutive checks; a single failed check does
  not create an incident.
- Keep modem-local API reachability as a separate status, so an internet
  outage while the modem remains locally responsive is distinguishable from
  a modem/API outage.
- On a state transition, record the event, the most recent good sample,
  ongoing samples during the outage, and the first sample after recovery.
- Do not issue modem control commands or restart it.

The incident record includes timestamps, probe outcomes, collection/API
errors, and all modem fields available at those times (for example signal
metrics, cell/band information, registration state, and uptime when supported).

## Dashboard

The read-only local dashboard uses Apache ECharts to present:

- Time-series plots for available radio metrics and connectivity status.
- Modem-local reachability and internet-probe state.
- Incident and recovery markers aligned with the measurement timeline.
- An incident list with start/end times, duration, and available context.
- Time-range selection and CSV export for collected samples and incidents.

Unavailable modem metrics are omitted or explicitly marked unavailable; the
dashboard must not imply that missing data is a measured zero. The dashboard
has no controls for modem configuration or recovery actions.

## Read-only API for AI agents

FastAPI exposes a versioned REST API and its generated OpenAPI specification
and Swagger UI. The API is read-only and supports querying current status,
incidents, time-bounded samples, and summaries, for example:
`GET /api/v1/status`, `/api/v1/incidents`, `/api/v1/samples`, and
`/api/v1/summary`. Time-range and field filters must be validated, limited to
the retained period, and paginated where appropriate. OpenAPI is available at
`/openapi.json` and Swagger UI at `/docs`.

API and dashboard access require a locally configured token. The dashboard
prompts for the token and keeps it only for the current browser session; API
requests use bearer-token authentication. The API and dashboard are intended
for the trusted LAN and must not be exposed directly to the public internet.
Secrets are provided through local deployment configuration, are excluded
from version control, and are redacted from application logs and API
responses.

The repository will include an AI-agent diagnostic guide that explains
available fields, units where known, API usage, evidence limitations, and
how to compare incidents or look for recurring patterns. The user configures
their own agent to query the API; the application does not send telemetry to
an AI provider or execute agent-generated commands.

## Errors and security

- Authentication failures, unsupported modem operations, timeouts, and
  malformed responses are visible in logs and collection status.
- A failed poll does not overwrite the last good sample or silently create a
  success-shaped value.
- Credentials and API tokens are never included in logs, exported telemetry,
  or API responses.
- The application has no write/control API for the modem.
- Deployment instructions warn against forwarding the dashboard/API port from
  the internet.

## Verification

Automated tests cover:

- Successful and failed modem reads, including unsupported fields and invalid
  authentication.
- Internet loss while the modem's local interface remains available, modem
  local-interface loss, three consecutive failed connectivity checks, and
  recovery.
- Persistence and retrieval of samples/incidents with bounded time filters.
- API token enforcement, validation, read-only behavior, and secret
  redaction.
- Dashboard data for present and unavailable metrics.
- Docker image/Compose configuration and the documented local deployment path.

The initial compatibility check must confirm the H352-381's local API and
available metrics before the collector implementation is finalized. If the
existing "Huawei LTE" integration's protocol or endpoints are not accessible
or compatible, implementation must report that blocker and use a verified
local interface rather than silently falling back to Home Assistant.

## Repository

Create a private GitHub repository named `huawei-h352-381-monitor`. The
repository contains the application, Docker deployment files, tests, and the
AI-agent diagnostic guide. No modem credentials, API tokens, or real
telemetry samples are committed.
