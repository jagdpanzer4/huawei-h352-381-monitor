# Responsive Telemetry Dashboard

Date: 2026-11-26

## Purpose

Restore responsive behavior across the complete dashboard and make changing
radio and data-transfer behavior visible without plotting static device
attributes or misleading values.

## Approved design

### Responsive dashboard

- The whole page reflows at desktop, tablet, and phone widths: header actions,
  status cards, radio snapshot, range/export controls, charts, and incidents
  must not cause page-level horizontal overflow.
- Use the selected telemetry-workbench layout on wide screens: metric
  selectors sit beside the combined telemetry chart. On narrow screens, the
  selector moves above the chart.
- Only the telemetry chart's data viewport may scroll horizontally at narrow
  widths. Its controls, surrounding panel, reachability chart, and other
  dashboard sections remain within the page width.
- Resize both ECharts instances when their containers or the viewport change.
  The reachability chart remains fluid rather than acquiring horizontal
  scrolling.

### Metric discovery and eligibility

A read-only database inventory on 2026-11-26 found 148 samples, including 128
with radio metrics, spanning 2026-11-26 09:07–11:32 UTC. The following
variable scalar numeric radio values were stored as strings:

- `device.signal.rsrp`
- `device.signal.rsrq`
- `device.signal.rssi`
- `device.signal.sinr`
- `device.signal.cqi0`

`device.signal.band` is categorical text. `device.signal.dl_mcs`,
`device.signal.ul_mcs`, and `device.signal.txpower` are composite text rather
than scalar values. They are not plotted. `monitoring.status` contained no
variable numeric download or upload rate in the inspected database.

- Chartable series are discovered from the samples in the selected time range.
- Convert only recognized scalar numeric strings to numbers, including
  supported signal units. Do not parse arbitrary text by extracting a number
  from it.
- Include a metric only if it has at least two distinct finite numeric values
  in the selected range. Exclude all-null, constant, textual, and categorical
  metrics. Occasional null readings in an otherwise variable series remain
  gaps.
- Default all chartable metrics to selected. Provide separate Radio and Data
  transfer groups, individual metric toggles, and group-level select/clear
  controls. Both groups may be shown together.

### Data-transfer metrics

- Collect `monitoring.traffic_statistics` as an additional read-only modem
  sample, using the existing generic metrics storage.
- The live H352-381 endpoint returns `CurrentDownloadRate` and
  `CurrentUploadRate` as strings. Convert their byte-per-second values to
  bits per second by multiplying by eight; display human-readable bit rates.
  The endpoint also returns counters, but the dashboard does not need to
  derive rate from them when direct rate fields are available.
  The byte-to-bit conversion follows the endpoint example in
  [TrafficInfo.py](https://github.com/littlejo/huawei-lte-examples/blob/master/huawei-lte-monitoring/TrafficInfo.py).
- Allowlist this namespace in the existing safe metric filter; preserve the
  current API response shape and database schema.
- Parse only the two recognized scalar rate fields. A missing value,
  unsupported endpoint, or malformed rate creates a gap or an explicit
  unavailable state; never substitute zero or infer a rate from unrelated
  fields.
- Display a transfer series only after it has at least two distinct valid
  values in the selected range. If the modem supplies no usable rates, keep
  the group available but explain that variable transfer data is not yet
  available.

### Combined chart and radio snapshot

- Plot selected radio and transfer metrics together on a relative 0–100
  quality scale. For each metric, map the 5th percentile to 0 and the 95th
  percentile to 100, clipping outliers; use the observed minimum and maximum
  when the percentile bounds collapse. Reverse the scale for lower-is-better
  metrics. Retain original values and units in tooltips. Label the axis as
  relative, not as a physical measurement.
- Use direction-aware normalization. Higher RSRP, RSRQ, RSSI, SINR, CQI, and
  download/upload rates indicate improvement. A metric without a documented
  direction is not assigned a trend until its direction is defined.
- Use distinct series colors for the combined graph; reserve the lime,
  green, orange, red, and burgundy scale for trend status.
- The radio snapshot uses compact status rows (the selected Option A). Each
  eligible latest value has a colored trend label and a separate neutral
  relative-level label: above typical, typical, or below typical.
- Assign the relative-level label from the direction-adjusted quality
  percentile: at least 80 is above typical, at most 20 is below typical, and
  the interval between them is typical.
- Calculate trend from the median of the latest five valid samples against
  the median of the preceding five valid samples, oriented by whether higher
  or lower is better. Define the noise scale as the greater of 1.4826 times
  the median absolute deviation of adjacent differences and one tenth of the
  observed metric range. Divide the oriented change by this scale. Scores at
  least 1.5 are strong improvement (lime); scores in [0.5, 1.5) are
  improvement (green); scores in (-0.5, 0.5) are stable (orange); scores in
  (-1.5, -0.5] are worsening (red); scores at most -1.5 are strong
  degradation (burgundy). Fewer than ten valid samples yields a neutral
  “insufficient history” state.
- Do not imply that the relative-level label is an absolute carrier-grade
  threshold.

## Data flow and failure behavior

The collector adds the optional traffic-statistics response to each sample.
The existing samples API returns the additional metric keys without changing
its shape. The frontend converts eligible radio values and direct rate fields,
filters constant or nonnumeric series, normalizes the selected series, and
uses the same prepared values for the snapshot and chart. Unsupported or
malformed traffic data must not prevent collection of other modem metrics.
Surface transfer-data unavailability without inventing successful values.

## Non-goals

- Changing the existing sample interval, probe schedule, reachability checks,
  incident detection, or modem control behavior.
- Plotting device identity, fixed attributes, textual state, or composite
  values as numeric series.
- Changing persisted schema or public API response shapes.

## Verification

- Unit tests cover strict parsing of supported scalar values and units,
  rejection of composite/text fields, null/constant filtering, relative
  normalization, and trend direction/threshold behavior.
- Collector tests cover the optional traffic-statistics read, unsupported
  responses, and allowlisting. Frontend tests cover strict direct-rate
  parsing, missing/malformed values, and hiding empty or constant series.
- UI tests cover metric/group selection, accessible snapshot labels, and
  combined radio/transfer series.
- Verify the complete page at 320, 390, 768, and 1440 CSS pixels. Confirm no
  page-level horizontal overflow, telemetry-only horizontal scrolling on
  narrow screens, selector reflow, and chart resizing after viewport changes.
