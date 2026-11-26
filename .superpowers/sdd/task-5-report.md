# Task 5 implementation report

## Result

Implemented the authenticated read-only FastAPI API, Swagger/OpenAPI endpoints,
public health endpoint, typed responses, CSV exports, and lifespan management.
The API uses the existing monitor and database, including startup restoration
of persisted outage-detector state. Database helpers expose the latest retained
sample and latest retained probe cycle efficiently for `/api/v1/status`.
SQLite connections are opened and closed per database operation by the existing
database context manager; there is no long-lived connection to close at
shutdown.

Metric selection is limited to the five metric namespaces read by
`ModemReader`; UTC-only ranges are checked for ordering, retention, and future
bounds. Page size is limited to 1000. API models do not expose Settings, and
configured credentials and credential-named metric fields are excluded from
data responses. CSV output uses fixed headers and Python's CSV escaping.

## RED/GREEN API verification

The API tests were first run before implementation:

```text
$ python3 -m pytest tests/api -q
ImportError while loading conftest '/Volumes/Drewutnia/IoT/huawei fixer.worktrees/mam-problem-z-modemem-huawei-h352-381-5g/tests/api/conftest.py'.
tests/api/conftest.py:6: in <module>
    from huawei_monitor.api import create_app
E   ModuleNotFoundError: No module named 'huawei_monitor.api'
```

After implementation:

```text
$ python3 -m pytest tests/api -q
......................                                                   [100%]
22 passed in 0.40s
```

## Full-suite verification

```text
$ python3 -m pytest -q
....................................................................     [100%]
68 passed in 1.08s

$ python3 -m compileall -q src tests
$ git diff --check
```

Compile and whitespace checks completed without output or errors.

## Self-review and limitations

Confirmed that all data routes require constant-time bearer-token comparison,
`/healthz` exposes only health states, no write/control methods are registered,
range and pagination validation are applied before reads, CSV uses fixed
headers and escaping, and read endpoints only issue database queries. The
lifespan initializes/restores the monitor before starting it and cancels the
monitor task at shutdown.

Tests use a temporary SQLite database and an idle fake monitor. No modem
credentials were used and no live device or external probe was contacted.
Live H352-381 compatibility and collector operation remain unverified.

## Reviewer follow-up

Validation errors now return a generic 422 body without FastAPI's default raw
input values. The supported `python -m huawei_monitor.main` serving entry point
sets `access_log=False`, preventing Uvicorn from logging raw request targets.
Protected OpenAPI operations now declare the required HTTP Bearer security
scheme; `/healthz` remains public.

Exact verification output:

```text
$ python3 -m pytest tests/api -q
........................                                                 [100%]
24 passed in 0.53s

$ python3 -m pytest -q
......................................................................   [100%]
70 passed in 1.17s

$ python3 -m compileall -q src tests
$ git diff --check
```

Compile and whitespace checks completed without output or errors. Regression
tests assert secret query inputs are absent from 422 responses, the serving
entry point disables access logging, and every protected OpenAPI operation
references the HTTP Bearer scheme.
