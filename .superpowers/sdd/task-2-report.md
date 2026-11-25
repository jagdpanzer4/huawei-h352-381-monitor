# Task 2 implementation report

## Result

Established typed Pydantic settings and records, async SQLite persistence, and
the requested project/test setup. Project metadata retains the Python 3.12+
compatibility target; this worktree was exercised with Python 3.13.7.

## TDD evidence

Installed the declared package and test dependencies:

```text
$ python3 -m pip install -e '.[test]'
Successfully built huawei-h352-381-monitor and huawei-lte-api
... completed successfully (exit code 0)
```

### RED

Before creating `config.py`, `models.py`, and `db.py`:

```text
$ python3 -m pytest tests/unit/test_config.py tests/unit/test_db.py -q
ImportError while loading conftest
ModuleNotFoundError: No module named 'huawei_monitor.models'
exit code 4
```

### GREEN

After implementation and focused test additions:

```text
$ python3 -m pytest -q
..........                                                               [100%]
10 passed in 0.12s
```

Additional verification completed successfully:

```text
$ python3 -m compileall -q src tests
$ git diff --check
```

The focused suite exercises default sampling/probe/retention settings, short
token and non-two-probe validation, UTC timestamp validation, sample and probe
round trips, incident recovery time, query pagination and limits, summary
counts, retained-range filtering, and pruning while retaining open incidents.

## Changed files

- `.env.example` — safe defaults and empty credentials/token.
- `.gitignore` — excludes environment secrets, SQLite data, and build/test output.
- `README.md` — local setup skeleton and retention/security notes.
- `pyproject.toml` — Python 3.12+ metadata, runtime/test dependencies, pytest setup.
- `src/huawei_monitor/__init__.py`
- `src/huawei_monitor/config.py` — validated URLs, required 32-character token,
  timing/retention defaults, and exactly two probe URLs.
- `src/huawei_monitor/models.py` — UTC timestamped snapshot, probe, sample,
  incident, and transition models.
- `src/huawei_monitor/db.py` — SQLite schema, JSON metrics, bound SQL values,
  async writes/queries, pagination validation, summaries, and pruning.
- `tests/conftest.py`
- `tests/unit/test_config.py`
- `tests/unit/test_db.py`

The extra `query_probes` retrieval method supports the required probe
round-trip verification. Credentials and API tokens are not represented in
the persistence schema.

## Commit

- `731b607206a664adbe97a1c3e45a8057bf30a615`
- `feat: add monitor configuration and storage`

## Self-review and concerns

Reviewed the persisted fields, SQL parameter binding, timestamp normalization,
retention filtering, and the open-incident pruning exception. No credentials
or API tokens are stored. No known implementation concerns remain. Automated
verification ran on Python 3.13.7; Python 3.12 itself was not available in the
worktree environment.

## Follow-up fix: probe error sanitization

Probe error strings are now reduced to the fixed, non-sensitive message
`probe failed` by `ProbeCheck` validation. `Database.save_probe` applies the
same sanitizer at the persistence boundary as defense in depth, including for
models modified with validation-bypassing `model_copy(update=...)`. Empty
errors remain `None`.

The regression test supplies exception text containing URL user information,
query credentials, and response/exception details. It verifies the model value,
queried value, and raw SQLite column contain only the generic message.

### Regression-test RED

Before the fix, the focused suite exposed the original exception text in the
stored/read value:

```text
$ python3 -m pytest tests/unit/test_config.py tests/unit/test_db.py -q
......F....                                                              [100%]
1 failed, 10 passed in 0.18s
```

### Focused verification GREEN

After the fix:

```text
$ python3 -m pytest tests/unit/test_config.py tests/unit/test_db.py -q
...........                                                              [100%]
11 passed in 0.13s
```

Follow-up fix commit:

- `409849f4433f0579bb6ec715e2b22e6d6846ecab`
- `fix: sanitize persisted probe errors`

## Follow-up fix: reject in-memory SQLite paths

`Settings` now rejects `DATABASE_PATH=:memory:` during validation, and
`Database` independently rejects `:memory:` at construction because each
operation uses a separate SQLite connection. The README now documents that a
persistent file path is required. Focused configuration and DB tests cover
both rejection points.

### Regression-test RED

Before the fix:

```text
$ python3 -m pytest tests/unit/test_config.py tests/unit/test_db.py -q
..F...F......                                                            [100%]
2 failed, 11 passed in 0.15s
```

### Focused verification GREEN

After the fix:

```text
$ python3 -m pytest tests/unit/test_config.py tests/unit/test_db.py -q
.............                                                            [100%]
13 passed in 0.14s
```

Follow-up fix commit:

- `fdf6f7c1f3a8e9850f86fff9a8e75a6d6ebd516c`
- `fix: reject in-memory database paths`
