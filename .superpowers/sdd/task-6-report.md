# Task 6 — Local ECharts dashboard

Implemented the responsive, same-origin dashboard with ECharts 5, in-memory bearer-token handling, range-based status/samples/incidents requests, incident and recovery markers, and CSV downloads. Added focused chart transformation tests and ignored generated frontend dependencies and build/test caches.

## Verification output

### Initial RED

The chart tests were run before `frontend/src/charts.ts` existed. Vitest failed at module resolution, as expected:

```text
> huawei-monitor-dashboard@1.0.0 test
> vitest --root .. --run

 RUN  v2.1.9 /Volumes/Drewutnia/IoT/huawei fixer.worktrees/mam-problem-z-modemem-huawei-h352-381-5g

 ❯ tests/frontend/charts.test.ts (0 test)

 FAIL  tests/frontend/charts.test.ts [ tests/frontend/charts.test.ts ]
Error: Failed to load url ../../frontend/src/charts (resolved id: ../../frontend/src/charts) in /Volumes/Drewutnia/IoT/huawei fixer.worktrees/mam-problem-z-modemem-huawei-h352-381-5g/tests/frontend/charts.test.ts. Does the file exist?
```

### Clean install

Command: `cd frontend && npm ci`

```text
added 49 packages, and audited 50 packages in 1s

17 packages are looking for funding
  run `npm fund` for details

1 moderate severity vulnerability

To address all issues (including breaking changes), run:
  npm audit fix --force

Run `npm audit` for details.
```

### Frontend tests and production build

Command: `cd frontend && npm test -- --run && npm run build`

```text
> huawei-monitor-dashboard@1.0.0 test
> vitest --root .. --run

 RUN  v4.1.12 /Volumes/Drewutnia/IoT/huawei fixer.worktrees/mam-problem-z-modemem-huawei-h352-381-5g


 Test Files  1 passed (1)
      Tests  3 passed (3)
   Start at  07:33:24
   Duration  359ms (transform 17ms, setup 0ms, import 273ms, tests 2ms, environment 0ms)


> huawei-monitor-dashboard@1.0.0 build
> tsc --noEmit && vite build

vite v8.3.8 building client environment for production...
transforming...
✓ 559 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                   0.59 kB │ gzip:   0.36 kB
dist/assets/index-BVq8IhTC.css    9.94 kB │ gzip:   2.99 kB
dist/assets/index-DrAHFY00.js   528.78 kB │ gzip: 176.08 kB

[plugin builtin:vite-reporter]
(!) Some chunks are larger than 500 kB after minification. Consider:
- Using dynamic import() to code-split the application
- Using build.rolldownOptions.output.codeSplitting to improve chunking: https://rolldown.rs/reference/OutputOptions.codeSplitting
- Adjust chunk size limit via build.chunkSizeWarningLimit.
✓ built in 134ms
```

### Python suite

The `pytest` executable is not on `PATH`; the equivalent module invocation completed:

Command: `python3 -m pytest -q`

```text
......................................................................   [100%]
70 passed in 1.37s
```

### Whitespace check

Command: `git diff --check`

```text
(no output; exit status 0)
```

## Concerns

- `npm audit` reports one moderate issue in the required ECharts 5.x runtime dependency; its suggested fix is ECharts 6.1.0, which conflicts with the ECharts 5 requirement.
- The production JS chunk is 528.78 kB minified (176.08 kB gzip), so Vite reports its default 500 kB chunk-size warning. All assets are bundled locally; there is no runtime CDN request.

## Review follow-up: probe history

The read-only API now exposes bounded, bearer-authenticated, paginated probe
history, and the dashboard charts each probe independently from modem samples.
Probe errors and credential-bearing names are sanitized. Missing probe cycles
remain gaps. Existing API endpoints are unchanged.

### Frontend tests and production build

Command: `cd frontend && npm test -- --run && npm run build`

```text
> huawei-monitor-dashboard@1.0.0 test
> vitest --root .. --run


 RUN  v4.1.12 /Volumes/Drewutnia/IoT/huawei fixer.worktrees/mam-problem-z-modemem-huawei-h352-381-5g


 Test Files  1 passed (1)
      Tests  4 passed (4)
   Start at  07:41:40
   Duration  368ms (transform 18ms, setup 0ms, import 267ms, tests 7ms, environment 0ms)


> huawei-monitor-dashboard@1.0.0 build
> tsc --noEmit && vite build

vite v8.3.8 building client environment for production...
transforming...
✓ 559 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                   0.59 kB │ gzip:   0.36 kB
dist/assets/index-BVq8IhTC.css    9.94 kB │ gzip:   2.99 kB
dist/assets/index-C_wbNGzk.js   529.14 kB │ gzip: 176.24 kB

[plugin builtin:vite-reporter]
(!) Some chunks are larger than 500 kB after minification. Consider:
- Using dynamic import() to code-split the application
- Use build.rolldownOptions.output.codeSplitting to improve chunking: https://rolldown.rs/reference/OutputOptions.codeSplitting
- Adjust chunk size limit for this warning via build.chunkSizeWarningLimit.
✓ built in 138ms
```

### API tests

Command: `python3 -m pytest -q tests/api`

```text
............................                                             [100%]
28 passed in 0.63s
```

### Full Python suite

Command: `python3 -m pytest -q`

```text
........................................................................ [ 97%]
..                                                                       [100%]
74 passed in 1.23s
```

### Whitespace check

Command: `git diff --check`

```text
(no output; exit status 0)
```

### Unresolved concerns

- The existing moderate npm audit advisory for required ECharts 5 remains unresolved; ECharts 6 is outside the task requirement.
- Vite still warns that the 529.14 kB minified bundle exceeds its 500 kB threshold.

## Final review follow-up

- FastAPI serves the built `frontend/dist` at `/` without shadowing API or docs.
- Probe timelines insert a null gap for missed cycles, tolerating polling jitter.
- New probe checks persist distinct stable configured-slot identities, even for
  URLs on the same host. Legacy rows remain hostname-grouped because their
  individual identities cannot be reconstructed.
- Incident queries, exports, and summary counts include incidents overlapping
  the requested interval, including recoveries and previously open incidents.
- Status exposes effective retention and probe interval; dashboard presets and
  defaults stay within retention with a one-minute safety margin.

### Frontend tests and build

Command: `cd frontend && npm test -- --run && npm run build`

```text
> huawei-monitor-dashboard@1.0.0 test
> vitest --root .. --run


 RUN  v4.1.12 /Volumes/Drewutnia/IoT/huawei fixer.worktrees/mam-problem-z-modemem-huawei-h352-381-5g


 Test Files  2 passed (2)
      Tests  9 passed (9)
   Start at  07:50:13
   Duration  478ms (transform 42ms, setup 0ms, import 403ms, tests 10ms, environment 0ms)


> huawei-monitor-dashboard@1.0.0 build
> tsc --noEmit && vite build

vite v8.3.8 building client environment for production...
transforming...
✓ 560 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                   0.59 kB │ gzip:   0.36 kB
dist/assets/index-CnAko4Dm.css    9.99 kB │ gzip:   3.01 kB
dist/assets/index-BYTcFoAc.js   530.06 kB │ gzip: 176.59 kB

[plugin builtin:vite-reporter]
(!) Some chunks are larger than 500 kB after minification. Consider:
- Using dynamic import() to code-split the application
- Use build.rolldownOptions.output.codeSplitting to improve chunking: https://rolldown.rs/reference/OutputOptions.codeSplitting
- Adjust chunk size limit for this warning via build.chunkSizeWarningLimit.
✓ built in 131ms
```

### API suite

Command: `python3 -m pytest -q tests/api`

```text
..............................                                           [100%]
30 passed in 0.77s
```

### Full Python suite

Command: `python3 -m pytest -q`

```text
........................................................................ [ 92%]
......                                                                   [100%]
78 passed in 1.44s
```

### Built-dashboard serving smoke test

FastAPI `TestClient` against the default `frontend/dist` and an idle monitor:

```text
GET /: 200
GET /assets/index-BYTcFoAc.js: 200
GET /assets/index-CnAko4Dm.css: 200
GET /docs: 200
GET /api/v1/status (no token): 401
```

### Whitespace check

Command: `git diff --check`

```text
(no output; exit status 0)
```

The existing moderate ECharts 5 audit advisory and Vite bundle-size warning
remain unresolved; ECharts 5 is required by the task.
