# Task 4 implementation report

## Result

Implemented independent HTTPS probes with a five-second timeout, a three-cycle
dual-failure incident detector, threaded read-only modem polling, independent
15-second probe and 60-second modem loops, health degradation for failures,
and daily retention pruning. Probe checks and modem samples are persisted
independently. Modem and probe error details are sanitized before persistence.
The existing modem adapter now preserves expected request/authentication/
unsupported-field handling while allowing unexpected field errors to reach the
monitor for stack-trace logging and degraded health.

## RED/GREEN evidence

The required focused tests were first run before creating the implementation
modules:

```text
$ python3 -m pytest tests/unit/test_probes.py tests/unit/test_monitor.py -q
ERROR tests/unit/test_probes.py
ERROR tests/unit/test_monitor.py
!!!!!!!!!!!!!!!!!!! Interrupted: 2 errors during collection !!!!!!!!!!!!!!!!!!!!
2 errors in 0.11s
```

The collection errors were the expected missing-module imports for
`huawei_monitor.probes` and `huawei_monitor.monitor`.

After implementation:

```text
$ python3 -m pytest tests/unit/test_probes.py tests/unit/test_monitor.py -q
...........                                                              [100%]
11 passed in 0.38s

$ python3 -m pytest tests/unit/test_modem.py tests/unit/test_db.py -q
..............                                                           [100%]
14 passed in 0.17s
```

The unexpected modem-error, HTTPS-only URL, and database error-sanitization
regressions were each observed failing before their respective fixes.

## Full-suite verification

```text
$ python3 -m pytest -q
.........................................                                [100%]
41 passed in 0.51s

$ python3 -m compileall -q src tests
$ git diff --check
```

Both compile and whitespace checks completed without output or errors.

Fresh pre-commit verification:

```text
$ python3 -m pytest -q
.........................................                                [100%]
41 passed in 0.55s
```

## Live compatibility

**UNVERIFIED.** Tests used `httpx.MockTransport`, fake modem readers, and a
temporary SQLite database. No modem credentials were used and no device was
contacted. Live H352-381 compatibility remains unverified.

## Self-review

Confirmed that incident timestamps use the first dual-failure cycle, recovery
is triggered by either successful probe, both probe results are saved
independently, modem reads run in a worker thread, unexpected errors are not
silently treated as successful reads, and active incidents are retained.
No live device compatibility claim is made.

## Reviewer follow-up: restore open incidents and require HTTPS

Monitor initialization now restores the persisted open internet incident into
the outage detector before collection begins. Recovery after restart closes
that same incident. Settings reject probe URL pairs containing HTTP or another
scheme.

Regression tests were first observed failing:

```text
$ python3 -m pytest tests/unit/test_monitor.py::test_restart_restores_open_incident_and_recovery_closes_original tests/unit/test_config.py::test_probe_urls_must_both_use_https tests/unit/test_db.py::test_get_open_incident_returns_only_an_unrecovered_incident -q
FFF.F                                                                    [100%]
FAILED tests/unit/test_monitor.py::test_restart_restores_open_incident_and_recovery_closes_original
FAILED tests/unit/test_config.py::test_probe_urls_must_both_use_https[probe_urls0]
FAILED tests/unit/test_config.py::test_probe_urls_must_both_use_https[probe_urls1]
FAILED tests/unit/test_db.py::test_get_open_incident_returns_only_an_unrecovered_incident
4 failed, 1 passed in 0.19s
```

After implementation, the targeted regressions passed:

```text
$ python3 -m pytest tests/unit/test_monitor.py::test_restart_restores_open_incident_and_recovery_closes_original tests/unit/test_config.py::test_probe_urls_must_both_use_https tests/unit/test_db.py::test_get_open_incident_returns_only_an_unrecovered_incident -q
.....                                                                    [100%]
5 passed in 0.18s
```

Focused and full verification:

```text
$ python3 -m pytest tests/unit/test_probes.py tests/unit/test_monitor.py tests/unit/test_config.py tests/unit/test_db.py -q
..............................                                           [100%]
30 passed in 0.62s

$ python3 -m pytest -q
..............................................                           [100%]
46 passed in 0.67s

$ python3 -m compileall -q src tests
$ git diff --check
```

The restart test uses a persistent temporary SQLite file, creates an open
incident, initializes a second monitor from that database, confirms no
duplicate incident is created, and verifies recovery closes the original ID.
No modem was contacted; live H352-381 compatibility remains **UNVERIFIED**.

Fresh pre-commit full-suite verification:

```text
$ python3 -m pytest -q
..............................................                           [100%]
46 passed in 0.60s
```
