# Task 3 implementation report

## Result

Implemented a synchronous, read-only Huawei LTE adapter and an opt-in local
compatibility checker. The adapter calls only `device.information()`,
`device.signal()`, `monitoring.status()`, `net.net_mode()`, and
`net.current_plmn()`. Response keys are retained as namespaced metrics,
including explicit `None` values; unsupported and failed reads are recorded
with fixed, sanitized messages. The checker reads modem settings only from the
process environment and does not print credentials or metric values.

The `.env.example` no longer preselects a LAN address. README instructions
describe the local check and warn against sharing output that may include
private identifiers.

## TDD evidence

### RED

Before adding the adapter, the focused modem tests failed because the module
did not exist:

```text
$ python3 -m pytest tests/unit/test_modem.py -q
==================================== ERRORS ====================================
__________________ ERROR collecting tests/unit/test_modem.py ___________________
ImportError while importing test module '/Volumes/Drewutnia/IoT/huawei fixer.worktrees/mam-problem-z-modemem-huawei-h352-381-5g/tests/unit/test_modem.py'.
Traceback:
/Library/Frameworks/Python.framework/Versions/3.13/lib/python3.13/importlib/__init__.py:88: in import_module
    return _bootstrap._gcd_import(name[level:], package, level)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
tests/unit/test_modem.py:10: in <module>
    from huawei_monitor.modem import ModemReader
E   ModuleNotFoundError: No module named 'huawei_monitor.modem'
=========================== short test summary info ============================
ERROR tests/unit/test_modem.py
!!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!
1 error in 0.05s
```

### GREEN

After implementation, the focused adapter and checker tests passed:

```text
$ python3 -m pytest tests/unit/test_modem.py tests/unit/test_check_modem.py -q
......                                                                   [100%]
6 passed in 0.07s
```

Full test suite and static checks:

```text
$ python3 -m pytest -q
...................                                                      [100%]
19 passed in 0.18s
$ python3 -m compileall -q src tests
$ git diff --check
```

Tests use fake clients and local model data only; no modem or credentials were
used.

## Live compatibility

**UNVERIFIED.** No modem LAN address or modem credentials were available, and
no device was contacted. The checker has not been run against an H352-381.
Users must run `python3 -m huawei_monitor.check_modem` locally with their modem
environment configured and inspect its output before relying on collected
fields. Do not treat mocked tests or this implementation as real-device
verification.

## Changed files

- `.env.example`
- `README.md`
- `src/huawei_monitor/modem.py`
- `src/huawei_monitor/check_modem.py`
- `tests/unit/test_modem.py`
- `tests/unit/test_check_modem.py`

## Self-review

Confirmed that no API write/control methods are called, exception details are
never persisted or printed, and connection credentials are not included in
checker output. All five reads are attempted independently, so an unsupported
endpoint does not hide other response groups. Live H352-381 behavior remains
the explicit limitation above.
