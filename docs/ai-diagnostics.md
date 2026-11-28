# Read-only AI diagnostics

Use the local dashboard/API as evidence, not as a modem control interface.
The H352-381 has not been verified on physical hardware. Run the local
`huawei_monitor.check_modem` checker described in the README first.

An agent should run locally on the trusted NAS or LAN, with explicit operator
authorization. Do not relay telemetry, exports, credentials, or the token to
an external AI service, logs, or another destination. Review any results for
private identifiers before sharing. Obtain the token securely from the operator;
never put it in a URL, source file, transcript, or saved command history.
Use `Authorization: Bearer <token>` for every `/api/v1/*` request. `/docs`
and `/openapi.json` describe the API and are available without authentication;
`/healthz` exposes collector health without authentication. Browser requests
should use the same origin as the dashboard.

## Workflow

1. Read `/api/v1/status`: `modem_reachable`, `internet_available`,
   `last_sample_at`, current `metrics`, effective `retention_days`,
   `sample_interval_seconds`, and `probe_interval_seconds`. Null means
   unknown, not failure; a latest result can be stale. Use `/healthz` to
   check collector health separately.
2. Select a bounded UTC interval around an incident, within
   `retention_days`, with `start` before `end` and `end` no later than now.
   Supply ISO-8601 timestamps with `Z` or `+00:00`. The range endpoints
   `/api/v1/samples`, `/api/v1/probes`, `/api/v1/incidents`, and
   `/api/v1/summary` all require `start` and `end`. Historical incidents
   overlapping the interval can start before it.
3. Fetch `/api/v1/incidents` and `/api/v1/summary`, then compare
   `/api/v1/samples` and `/api/v1/probes` around each event. Samples contain
   `timestamp`, `modem_reachable`, and `metrics`; optional comma-separated
   `fields` selects fully qualified metric names. Probes contain `timestamp`,
   hostname `name`, configured slot `probe_name`, `success`, and sanitized
   `error`. Old rows may have a null `probe_name`; the hostname cannot
   distinguish legacy probes sharing a host.
4. Paginate samples, probes and incidents using `limit` (1–1000, default 100)
   and `offset` (default 0); continue until fewer than `limit` items are
   returned. `/api/v1/export.csv` takes the same bounds and `kind=samples` or
   `kind=incidents`, plus optional sample `fields`; it exports the full range.
   Incident CSV rows also contain JSON arrays of up to three retained modem
   samples before each incident and failed probes from its initial cycle.
   Context can precede the selected range; empty arrays mean no retained data.
   Full probe history is available through the paginated JSON endpoint.
5. Report observations, timestamps, missing evidence and plausible
   alternatives. Correlation is not proof of cause. Probe failures can be
   caused by the target or route as well as the connection; two failures do
   not identify a root cause. Never claim a diagnosis is certain from
   correlated signal values alone.

`metrics` are raw modem-provided values, potentially strings with units and
model-specific names. Where the modem identifies them, RSRP and RSRQ signal
power/quality are typically in dBm and dB respectively; SINR is typically dB.
Verify the modem's own units and naming before comparisons. Missing fields,
nulls, unsupported reads, unknown units, or gaps are unknown—not zero and not
proof that a feature is absent. `modem_reachable` reflects the collector's
assessment of the modem read, not a guarantee that every field is available;
probe success independently reflects the configured HTTPS endpoint. Internet
incidents are inferred from repeated probe failures and should be interpreted
alongside both histories.
