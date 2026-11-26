# Reachability Availability Lanes

Date: 2026-11-26

## Purpose

Make modem and individual internet-probe availability easier to compare over
time, especially when diagnosing short or recurring outages.

## Goals

- Show a separate horizontal timeline lane for the modem and each monitored
  probe, aligned to one shared time axis.
- Draw a colored segment only while that source is reachable. A failed
  reading or missing reading creates a visible gap; the segment resumes at
  the next successful reading.
- Keep the modem orange and assign probes stable, distinct cool colors from
  green and purple hues.
- Preserve the selected time range, tooltips, and incident/recovery markers.
- Keep the chart responsive and the lane labels legible at narrow widths.

## Data and rendering

The chart continues to consume the existing modem samples, probe history, and
incident markers. No API or collection changes are needed. Modem and probe
series remain independent and share timestamps on the horizontal axis.

Each source occupies a fixed vertical lane. Reachable values render as thick,
horizontal ECharts line segments at that lane's position. Unreachable (`0`)
and missing (`null`) values render as gaps rather than a lower "offline"
state. The modem lane is always first; probe lanes follow their existing
stable identity order. Colors are determined by source identity/order so
changing the visible time range does not change a probe's color.

Incident and recovery markers remain vertical annotations across the shared
time axis. The chart legend continues to identify and toggle each source.
When no reachability data exists for the selected range, retain the current
empty-state message.

## Non-goals

- Changing probe schedules, modem collection, incident detection, or API
  response shapes.
- Changing the radio-metrics chart or other dashboard sections.
- Adding controls or actions to reconnect to or restart the modem.

## Verification

- Add focused frontend tests for one lane per source, stable color assignment,
  and gaps for both failed and missing readings.
- Run the frontend test suite and production build.
- Inspect the live dashboard at desktop and narrow viewport widths; confirm
  lane labels, color distinction, gaps, and incident markers remain readable.
