# Huawei H352-381 Stability Monitor

Local monitoring for a Huawei H352-381 5G CPE. The service records modem
measurements, independent connectivity checks, and outage incidents in SQLite.

## Local setup

Python 3.12 or newer is required. Copy `.env.example` to `.env`, set the modem
credentials and a locally generated API token (at least 32 characters), then
install and run the application:

```bash
python -m pip install -e .
```

The default sample interval is 60 seconds, probe interval is 15 seconds, and
record retention is 90 days. `DATABASE_PATH` must be a persistent file path;
SQLite's `:memory:` path is not supported. Keep `.env` and the SQLite database
private.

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
