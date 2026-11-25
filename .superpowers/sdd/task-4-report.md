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
