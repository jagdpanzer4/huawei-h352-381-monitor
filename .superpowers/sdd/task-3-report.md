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

## Reviewer follow-up: constrain model identification

The checker now identifies a model only from explicit `DeviceName`, `Model`,
`DeviceModel`, `ProductName`, or `ProductModel` fields in device information.
`DeviceName` is the documented product-name field in `huawei-lte-api`; serial,
IMEI, IP, and other arbitrary information values are not model identifiers.

The regression test first failed because a serial value containing
`H352-381` was reported as the model:

```text
$ python3 -m pytest tests/unit/test_check_modem.py tests/unit/test_modem.py -q
..F....                                                                  [100%]
=================================== FAILURES ===================================
___________ test_checker_does_not_infer_model_from_non_model_values ____________

monkeypatch = <_pytest.monkeypatch.MonkeyPatch object at 0x109d95010>
capsys = <_pytest.capture.CaptureFixture object at 0x109cedf90>

    def test_checker_does_not_infer_model_from_non_model_values(
        monkeypatch, capsys
    ) -> None:
        monkeypatch.setenv("MODEM_URL", "http://router")
        snapshot = ModemSnapshot(
            timestamp=datetime.now(UTC),
            metrics={
                "device.information.SerialNumber": "H352-381-private-serial",
                "device.information.Imei": "H352-381-private-imei",
                "device.information.WanIPAddress": "H352-381-private-address",
                "device.information.notes": "H352-381 arbitrary text",
            },
        )

        with patch(
            "huawei_monitor.check_modem.ModemReader"
        ) as reader_class:
            reader_class.return_value.read.return_value = snapshot
            result = main()

        output = capsys.readouterr().out
        assert result == 0
>       assert "Detected model: unknown" in output
E       AssertionError: assert 'Detected model: unknown' in 'Detected model: H352-381-private-serial\nH352-381 compatibility: CONFIRMED for the returned read-only fields\nSupport...e.information.Imei\n- device.information.SerialNumber\n- device.information.WanIPAddress\n- device.information.notes\n'

tests/unit/test_check_modem.py:79: AssertionError
=========================== short test summary info ============================
FAILED tests/unit/test_check_modem.py::test_checker_does_not_infer_model_from_non_model_values
1 failed, 6 passed in 0.08s
```

After the fix, the exact focused checker/modem test run passed:

```text
$ python3 -m pytest tests/unit/test_check_modem.py tests/unit/test_modem.py -q
.......                                                                  [100%]
7 passed in 0.10s
```

H352-381 compatibility remains **UNVERIFIED** because no live modem was
available or contacted.

## Reviewer follow-up: nonzero exit for unverified compatibility

The checker now returns a nonzero status when no recognized model is found,
when a different model is detected, when metrics are empty, or when read
errors occur. It continues to print the sanitized `UNVERIFIED` compatibility
status and supported field names. Tests cover both unknown values and a
recognized non-H352-381 model.

Exact focused verification:

```text
$ python3 -m pytest tests/unit/test_check_modem.py tests/unit/test_modem.py -q
........                                                                 [100%]
8 passed in 0.10s
```

Live H352-381 compatibility remains **UNVERIFIED**; no modem was contacted.

## Reviewer follow-up: exact model matching and empty values

H352-381 compatibility now requires an exact model identifier after case,
whitespace, and hyphen normalization; strings that merely contain the model
text do not match. Empty or whitespace-only recognized model values are
treated as unknown. Mocked tests cover a negated model string, normalized
exact match, and empty values.

Exact focused verification:

```text
$ python3 -m pytest tests/unit/test_check_modem.py tests/unit/test_modem.py -q
............                                                             [100%]
12 passed in 0.09s
```

Live H352-381 compatibility remains **UNVERIFIED**; no modem was contacted.

## Reviewer follow-up: reject multiline model identifiers

The checker now rejects recognized model values containing multiple lines
instead of truncating to their first line. A regression test verifies that
`H352-381\nNot H352-381` is reported as unknown and exits nonzero.

Exact focused verification:

```text
$ python3 -m pytest tests/unit/test_check_modem.py tests/unit/test_modem.py -q
.............                                                             [100%]
13 passed in 0.08s
```

Live H352-381 compatibility remains **UNVERIFIED**; no modem was contacted.

## Reviewer follow-up: reject malformed and conflicting model fields

The checker now rejects model fields containing CR/LF before trimming or
normalization and treats multiple distinct, non-empty recognized model values
as unknown. Regression tests cover a leading newline before `H352-381` and
conflicting `DeviceName`/`Model` values.

Exact focused verification:

```text
$ python3 -m pytest tests/unit/test_check_modem.py tests/unit/test_modem.py -q
...............                                                          [100%]
15 passed in 0.07s
```

Live H352-381 compatibility remains **UNVERIFIED**; no modem was contacted.
