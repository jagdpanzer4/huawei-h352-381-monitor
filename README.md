# Huawei H352-381 Stability Monitor

Local monitoring for a Huawei H352-381 5G CPE. The service records modem
measurements, independent connectivity checks, and outage incidents in SQLite.

## Local setup

Python 3.12 or newer is required. Copy `.env.example` to `.env`, set the modem
credentials and a locally generated API token (at least 32 characters), then
install and run the application:

```bash
python -m pip install -e .
python -m huawei_monitor.main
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
