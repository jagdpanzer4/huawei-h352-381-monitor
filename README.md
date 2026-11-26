# Huawei H352-381 Stability Monitor

Local monitoring for a Huawei H352-381 5G CPE. The service records modem
measurements, independent connectivity checks, and outage incidents in SQLite.

## NAS deployment

Install Docker with Compose on the NAS. Copy `.env.example` to `.env`, restrict
it to your account (`chmod 600 .env`), and set `MODEM_URL`, `MODEM_USERNAME`,
`MODEM_PASSWORD`, and a unique `API_TOKEN` of at least 32 characters. Generate
the token locally, for example with `openssl rand -hex 32`. Never commit or
share `.env` or the token. Set two independent HTTPS `PROBE_URLS` as a JSON
array if the defaults are unsuitable. The probes contact those endpoints; no
modem measurements are sent to them.

The default `NAS_BIND_ADDRESS=127.0.0.1` limits access to the NAS itself. For
access from trusted LAN devices, set it to the NAS's specific LAN IP address;
`NAS_PORT` controls the host port (default 8000). Restrict access with the NAS
firewall to trusted clients; do not expose the service to the public internet.
HTTP and the token are not encrypted on the LAN, so use a trusted network.

```bash
cp .env.example .env
chmod 600 .env
# Edit .env privately before starting.
docker compose up -d --build
```

For networks that intercept TLS with a private CA, build with a trusted CA
bundle supplied as a BuildKit secret:
`docker build --secret id=build_ca,src=/path/to/ca-bundle.pem -t huawei-h352-381-monitor .`.
The certificate is used only during dependency downloads, not copied into the
image. To trust it for runtime probes too, pass the CA bundle through the
read-only Compose override. Set `RUNTIME_CA_FILE` to its absolute path in `.env`,
then run:

```sh
docker compose -f compose.yaml -f compose.runtime-ca.yaml up -d --build
```

Keep that setting in `.env` for later Compose commands that include this
override. Do not disable TLS verification.

Open `http://127.0.0.1:8000/` on the NAS, or the configured LAN address and
port from a trusted device. At first login, enter the API token in the
dashboard prompt; it stays in browser memory and is needed again after reload.
The dashboard and authenticated API share the same origin. Check
`docker compose logs monitor` if startup fails. Modem compatibility remains
unverified; run the checker below before relying on its readings.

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
Device information and the reboot action are available only to authenticated
clients. A reboot is requested explicitly; the service never restarts the
modem automatically.

The required ECharts 5 dependency has a moderate XSS advisory
[GHSA-fgmj-fm8m-jvvx](https://github.com/advisories/GHSA-fgmj-fm8m-jvvx);
the upstream fix is in ECharts 6.1.0, a breaking major upgrade. Keep access
restricted to trusted users and review advisories when updating dependencies.

## Local development

Python 3.12 or newer is required. Copy `.env.example` to `.env`, set the modem
credentials and a locally generated API token (at least 32 characters), then
set `DATABASE_PATH` to a writable local file such as `data/monitor.db`, and
install and run the application:

```bash
python3 -m pip install -e .
python3 -m huawei_monitor.main
```

The default sample interval is 60 seconds, probe interval is 15 seconds, and
record retention is 90 days. `DATABASE_PATH` must be a persistent file path;
SQLite's `:memory:` path is not supported. Keep `.env` and the SQLite database
private. Use the module entry point to serve the API; its Uvicorn access log is
disabled so request query strings are not written to logs.

Collection runs modem reads and the two independent HTTPS probes on separate
loops. An internet incident opens after both probes fail on three consecutive
15-second cycles; its start time is recorded at the first failed cycle and it
recovers when either probe succeeds. Probe outcomes and modem samples are
stored independently, and retention pruning runs once per day while preserving
open incidents.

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

Build the bundled local assets with `cd frontend && npm ci && npm run build`,
then start the service from the project root and open `http://localhost:8000/`.
FastAPI serves `frontend/dist` at `/` and keeps `/api/v1/*`, `/docs`, and
`/healthz` available on the same origin. The production container must place
the build at `frontend/dist` relative to its working directory. If the build
directory is absent, the API still starts but the dashboard is unavailable.
The dashboard requests the API token at runtime and keeps it only in memory.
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

H352-381 compatibility has not been verified against a physical modem. Before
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
