# Huawei H352-381 Stability Monitor

## Why I decided to create this app?

After houndreds of useless messages exchanged with my data carrier, trying to diagnose my issues with 5G modem (losing connection with network), I decided to collect the data by myself, because (tfu!) huawei is not allowing to downlad the logs from device.... (most probably, it;s for Chinese spies only... :))  

This app is simple, local monitoring solution for a Huawei H352-381 5G CPE. The service records modem
measurements, independent connectivity checks, and outage incidents in SQLite.
The Huiwatch dashboard visualizes radio and transfer history, availability
and traffic volumes. It runs locally and can suggest a modem reboot after an
outage; reconnect and reboot actions require explicit user confirmation.

![HUIWATCH App screen](docs/huiwatch.jpg)

## Installation with Docker

These instructions work on a NAS or another computer that can reach the modem.
Install Git, Docker and Docker Compose, then clone the repository:

```bash
git clone https://github.com/jagdpanzer4/huawei-h352-381-monitor.git
cd huawei-h352-381-monitor
```

Copy `.env.example` to `.env`, restrict it to your account and edit it privately:

```bash
cp .env.example .env
chmod 600 .env
```

Set `MODEM_URL` to the modem's local URL and `MODEM_PASSWORD` to its login
password. If the modem's login page has no username field, leave
`MODEM_USERNAME` empty: the modem library uses `admin` by default when a
password is supplied. Otherwise, set the modem username explicitly.

Set `API_TOKEN` to a separate, unique token of at least 32 characters, generated
locally, for example with `openssl rand -hex 32`. This token is for the
dashboard, not the modem password. An ordinary hexadecimal token can be
entered in `.env` without quotes. Never commit or share `.env` or the token.
Set two independent HTTPS `PROBE_URLS` as a JSON array if the defaults are
unsuitable. The probes contact those endpoints; no modem measurements are sent
to them.

The default `NAS_BIND_ADDRESS=127.0.0.1` limits access to the NAS itself. For
access from trusted LAN devices, set it to the NAS's specific LAN IP address;
`NAS_PORT` controls the host port (default 8000). Restrict access with the NAS
firewall to trusted clients; do not expose the service to the public internet.
HTTP and the token are not encrypted on the LAN, so use a trusted network.

```bash
docker compose up -d --build
```

For networks that intercept TLS with a private CA, set `RUNTIME_CA_FILE` in
`.env` to the absolute path of a trusted CA bundle. To use it for dependency
downloads during the build as well as for runtime probes, build the image with
a BuildKit secret and use the read-only Compose override:

```sh
docker build --secret id=build_ca,src=/path/to/ca-bundle.pem \
  -t "$(docker compose -f compose.yaml -f compose.runtime-ca.yaml config --images)" .
docker compose -f compose.yaml -f compose.runtime-ca.yaml up -d --no-build
```

Replace the example path with the CA bundle path. The build secret is used for
dependency downloads and is not copied into the image; the override mounts the
bundle read-only for probes. The runtime container's user must be able to read
the bundle. Keep the setting in `.env` and include both
Compose files in later Compose commands. Repeat the secret-backed build when
updating the image; `docker compose up --build` does not supply that secret.
Do not disable TLS verification.

Open `http://127.0.0.1:8000/` on the NAS, or the configured LAN address and
port from a trusted device. At first login, enter the API token in the
dashboard prompt. After successful authentication the token is saved in the
tab's session storage, so reloading the tab keeps the session. Disconnect
removes it; closing the tab normally ends the session.
The dashboard and authenticated API share the same origin. Check
`docker compose logs monitor` if startup fails. Available modem fields and
reboot support can vary by firmware; use the checker below to inspect the
read-only fields available on your device.

To restart or stop the service without removing its data:

```bash
docker compose restart monitor
docker compose stop monitor
```

The named volume `monitor-data` holds SQLite at `/data/monitor.db`. Records
are retained for 90 days by default (`RETENTION_DAYS`); open incidents are
preserved. Back up regularly: stop the service with `docker compose stop`, copy
`/data/monitor.db` out of the stopped container using
`docker compose cp monitor:/data/monitor.db ./monitor-backup.db`, protect the
backup as private telemetry, then restart with `docker compose start`. Stopping
ensures a consistent copy; back up any SQLite sidecars as well if present.
Do not remove the volume when updating the image.

The API exposes samples, probes, incidents, summary and CSV export. Use
`/docs` or the [AI diagnostics guide](docs/ai-diagnostics.md) for authenticated
queries, pagination and safe interpretation. Probe history is at
`/api/v1/probes`.
Device information and modem actions are available only to authenticated
clients. The service never reconnects or reboots the modem automatically.

The required ECharts 5 dependency has a moderate XSS advisory
[GHSA-fgmj-fm8m-jvvx](https://github.com/advisories/GHSA-fgmj-fm8m-jvvx);
the upstream fix is in ECharts 6.1.0, a breaking major upgrade. Keep access
restricted to trusted users and review advisories when updating dependencies.

## Local development

Python 3.12 or newer and Node.js 22 are required. Copy `.env.example` to
`.env`, set the modem credentials and a locally generated API token (at least
32 characters), then set `DATABASE_PATH` to a writable local file such as
`data/monitor.db`, and install the application and build the dashboard:

```bash
python3 -m pip install -e .
(cd frontend && npm ci && npm run build)
python3 -m huawei_monitor.main
```

Open `http://127.0.0.1:8000/` and enter the API token. Run these commands
from the project root.

The default sample interval is 60 seconds, probe interval is 15 seconds, and
record retention is 90 days. `DATABASE_PATH` must be a persistent file path;
SQLite's `:memory:` path is not supported. Keep `.env` and the SQLite database
private. Use the module entry point to serve the API; its Uvicorn access log is
disabled so request query strings are not written to logs.

Collection runs modem reads and the two independent HTTPS probes on separate
loops. An internet incident opens after both probes fail on three consecutive
probe cycles (15 seconds each by default); its start time is recorded at the
first failed cycle and it recovers when either probe succeeds. Probe outcomes
and modem samples are stored independently, and retention pruning runs once
per day while preserving open incidents.

Static device details are stored separately from frequent telemetry, with at
most one historical snapshot per 24 hours. Previously collected samples are
not rewritten. Changed details remain highlighted until acknowledged; device
identifiers and database backups must be kept private. The modem's uptime is
read as a dynamic value. After two failed cycles of both probes the dashboard
offers a reboot, while incident recording continues to use three failed cycles.

Traffic volumes use changes in the modem's total download and upload byte
counters. Days and months use `Europe/Warsaw`, including daylight-saving
transitions. The collector saves each completed day's totals separately; the
current day is reconstructed from retained samples after a service restart.
Missing measurements, a counter reset or a modem reboot can make totals
partial. Traffic between measurements crossing midnight is attributed to the
day of the later measurement and is therefore approximate. Monthly totals
combine saved days and the current day and are marked partial if days are
missing. Daily summaries follow the configured retention period.

The authenticated read-only endpoint `/api/v1/probes` returns probe history as
`items` with `timestamp`, `name`, stable configured-slot `probe_name`,
`success`, and sanitized `error`, plus
`limit` and `offset`. It accepts the same UTC `start` and `end` retention
bounds and pagination as `/api/v1/samples`. The dashboard charts each probe
separately from modem reachability.
Existing database rows created before probe identifiers were added retain a
null `probe_name` and are grouped by their legacy hostname; same-host legacy
results cannot be distinguished retrospectively.

## Dashboard

After connecting with the API token:

- **Modem link** shows local reachability and device uptime. **Internet** shows
  probe status and download/upload totals for today and this month.
- **Radio snapshot** shows the latest available variable radio metrics and
  their trends, with each reading's timestamp. A reading is marked **Stale**
  if it is missing from the latest modem sample or older than two configured
  sampling intervals. Colors and levels are relative to the selected history,
  not absolute signal-quality thresholds. The radio help explains the metrics.
- **Device information** shows basic modem details separately from telemetry;
  changed details can be acknowledged.
- **Telemetry** offers 1-hour to 30-day ranges and separate radio and transfer
  metric controls. Both groups can be displayed together; hovering over a
  metric highlights its line. Radio and rate metrics with no variation or no
  valid data in the selected range are omitted. Daily download and upload
  volumes are cumulative for each Warsaw calendar day. The chart normalizes
  each series independently; hover over it for actual values and units.
- **Reachability** shows a separate lane for the modem and each internet
  probe. Gaps indicate failed or missing readings. Incident and recovery
  markers, the incident list and CSV exports help investigate outages. Each
  incident CSV row includes up to three retained modem samples from before
  its start and failed internet probes from the first failure cycle, both as
  timestamped JSON arrays. Context can precede the selected range; missing
  records are represented by empty arrays.
- **Refresh** reloads the data; **Disconnect** clears the tab's token.
  **Reconnect network** opens a confirmation dialog and shows the modem's
  response. The request uses Huawei's `net/reconnect` command without changing
  the configured network selection; firmware determines whether it triggers
  a full network registration. If it fails, the dialog suggests a reboot.
  **Reboot device** requires separate confirmation. After two failed cycles
  of both probes, the dashboard also offers a reboot; it is never automatic.

FastAPI serves `frontend/dist` at `/` and keeps `/api/v1/*`, `/docs`, and
`/healthz` available on the same origin. The production container must place
the build at `frontend/dist` relative to its working directory. If the build
directory is absent, the API still starts but the dashboard is unavailable.
The dashboard keeps the token in browser `sessionStorage` after successful
authentication. It is accessible to scripts running on the same origin, so
use a trusted browser and restrict access to the service. Browser session
restore or duplicated tabs may retain a copy; clear site data when necessary.
The authenticated `POST /api/v1/reconnect` reports whether the modem accepted
the request, not whether the network has recovered. Availability of the
command depends on the modem's firmware.
The red reboot control and the outage prompt both require a user action.
The authenticated `POST /api/v1/reboot` sends a reboot request to the modem;
an accepted request does not guarantee that the device has restarted.
`GET /api/v1/device-information` returns the latest known basic details and
unacknowledged changes; `POST /api/v1/device-information/acknowledge`
acknowledges them with a JSON body containing the last observed `revision`.
If information changed since it was read, the action returns HTTP 409 instead
of clearing changes that have not been reviewed.
The authenticated `GET /api/v1/traffic` returns current-day and current-month
totals together with cumulative chart points for the requested UTC time range;
byte units are displayed using decimal kB, MB, GB and TB.

## Verify modem compatibility

Full compatibility across firmware versions has not been verified. Before
relying on collected modem fields, run the opt-in, read-only compatibility
check from a machine that can reach your modem. It uses only the process
environment; set the URL and credentials in your local shell:

```bash
MODEM_URL="<your modem LAN URL>" \
MODEM_USERNAME="<your modem username>" \
MODEM_PASSWORD="<your modem password>" \
python3 -m huawei_monitor.check_modem
```

The check calls the same read-only API methods used by the adapter. It prints
the detected model, supported metric names, and sanitized errors; it never
prints credentials or response values. Metric names and model details may
still contain private network identifiers, so do not paste or share the
output without reviewing it. A successful check is evidence only for the
fields reported by that run.
