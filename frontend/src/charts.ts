import * as echarts from 'echarts/core';
import { LineChart } from 'echarts/charts';
import {
  AriaComponent,
  GraphicComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TooltipComponent,
} from 'echarts/components';
import type {
  EChartsOption,
  MarkLineComponentOption,
  SeriesOption,
} from 'echarts';
import { CanvasRenderer } from 'echarts/renderers';
import type { Incident, Probe, Sample, TrafficPoint } from './api';

echarts.use([
  AriaComponent,
  CanvasRenderer,
  GraphicComponent,
  GridComponent,
  LegendComponent,
  LineChart,
  MarkLineComponent,
  TooltipComponent,
]);

export type TelemetryPoint = [timestamp: string, value: number | null];

type Point = TelemetryPoint;

export interface ChartSeries {
  name: string;
  data: Point[];
}

export type MetricGroup = 'radio' | 'transfer';
export type MetricDirection = 'higher' | 'lower';
export type MetricTrend =
  | 'strong-improvement'
  | 'improving'
  | 'stable'
  | 'worsening'
  | 'strong-degradation'
  | 'insufficient-history';
export type MetricLevel = 'above-typical' | 'typical' | 'below-typical';

export interface TelemetryMetric {
  key: string;
  label: string;
  group: MetricGroup;
  unit: string;
  direction: MetricDirection;
  data: TelemetryPoint[];
  partialTimestamps?: string[];
}

export interface SnapshotMetric {
  key: string;
  label: string;
  value: number;
  timestamp: string;
  unit: string;
  trend: MetricTrend;
  level: MetricLevel;
}

export interface ReachabilityLane {
  name: string;
  color: string;
  data: Point[];
}

export interface TimelineMarker {
  timestamp: string;
  kind: 'incident' | 'recovery';
  label: string;
}

export interface DashboardChartData {
  telemetryMetrics: TelemetryMetric[];
  connectivitySeries: ChartSeries[];
  markers: TimelineMarker[];
}

export interface DashboardChartController {
  update(data: DashboardChartData, selectedMetricKeys: ReadonlySet<string>): void;
  highlight(key: string | null): void;
  dispose(): void;
}

export function formatDeviceUptime(value: unknown): string {
  if ((typeof value !== 'string' && typeof value !== 'number') ||
      (typeof value === 'string' && !/^\d+$/.test(value.trim()))) return 'Unavailable';
  const seconds = Number(value);
  if (!Number.isSafeInteger(seconds) || seconds < 0) return 'Unavailable';
  return `${Math.floor(seconds / 3600)} h ${Math.floor(seconds % 3600 / 60)} min`;
}

export function telemetryLineStyle(
  key: string, highlighted: string | null, color: string,
): { width: number; color: string; opacity: number } {
  return {
    width: 1,
    color: key === highlighted ? '#ff3b4f' : color,
    opacity: highlighted && key !== highlighted ? 0.25 : 1,
  };
}

const telemetryDefinitions = [
  {
    key: 'device.signal.rsrp',
    label: 'RSRP',
    group: 'radio',
    unit: 'dBm',
    direction: 'higher',
  },
  {
    key: 'device.signal.rsrq',
    label: 'RSRQ',
    group: 'radio',
    unit: 'dB',
    direction: 'higher',
  },
  {
    key: 'device.signal.rssi',
    label: 'RSSI',
    group: 'radio',
    unit: 'dBm',
    direction: 'higher',
  },
  {
    key: 'device.signal.sinr',
    label: 'SINR',
    group: 'radio',
    unit: 'dB',
    direction: 'higher',
  },
  {
    key: 'device.signal.cqi0',
    label: 'CQI',
    group: 'radio',
    unit: '',
    direction: 'higher',
  },
  {
    key: 'monitoring.traffic_statistics.CurrentDownloadRate',
    label: 'Download',
    group: 'transfer',
    unit: 'bps',
    direction: 'higher',
  },
  {
    key: 'monitoring.traffic_statistics.CurrentUploadRate',
    label: 'Upload',
    group: 'transfer',
    unit: 'bps',
    direction: 'higher',
  },
] as const;

type TelemetryDefinition = (typeof telemetryDefinitions)[number];
const trafficRateKeys = new Set([
  'monitoring.traffic_statistics.CurrentDownloadRate',
  'monitoring.traffic_statistics.CurrentUploadRate',
]);

const modemReachabilityColor = '#f0a85e';
const probeReachabilityColors = ['#52b99c', '#a58bd8', '#8cc4a5', '#9279c8'];
// Keep assignments for the page lifetime even when a range omits a probe.
const assignedProbeColors = new Map<string, string>();
const usedProbeColors = new Set<string>();

function probeIdentity(name: string): string {
  if (!name.startsWith('Probe: ')) return name;
  return name.slice('Probe: '.length).split(' (', 1)[0] || name;
}

function probeReachabilityColor(name: string): string {
  const identity = probeIdentity(name);
  const assigned = assignedProbeColors.get(identity);
  if (assigned) return assigned;

  let hash = 0;
  for (const character of identity) {
    hash = (hash * 31 + character.charCodeAt(0)) >>> 0;
  }
  let color = '';
  for (let offset = 0; offset < probeReachabilityColors.length; offset++) {
    const candidate = probeReachabilityColors[(hash + offset) % probeReachabilityColors.length];
    if (!usedProbeColors.has(candidate)) {
      color = candidate;
      break;
    }
  }
  if (!color) {
    let index = 0;
    do {
      const hue = (index % 2 === 0 ? 130 : 250) + (index * 17 % 45);
      const lightness = 45 + (Math.floor(index / 90) % 10) * 2;
      const saturation = 50 + Math.floor(index / 900) * 0.01;
      color = `hsl(${hue}, ${saturation}%, ${lightness}%)`;
      index++;
    } while (usedProbeColors.has(color));
  }
  assignedProbeColors.set(identity, color);
  usedProbeColors.add(color);
  return color;
}

export function buildReachabilityLanes(
  series: ChartSeries[],
): ReachabilityLane[] {
  return series.map((item, laneIndex) => {
    const color =
      item.name === 'Modem'
        ? modemReachabilityColor
        : probeReachabilityColor(item.name);
    return {
      name: item.name,
      color,
      data: item.data.map(([timestamp, value]): Point => [
        timestamp,
        value === 1 ? laneIndex : null,
      ]),
    };
  });
}

export function transformDashboardData(
  samples: Sample[],
  incidents: Incident[],
  probes: Probe[] = [],
  probeIntervalSeconds = 15,
): DashboardChartData {
  const orderedSamples = [...samples].sort(
    (left, right) => Date.parse(left.timestamp) - Date.parse(right.timestamp),
  );
  const telemetryMetrics: TelemetryMetric[] = telemetryDefinitions.flatMap(
    (definition) => {
      const data = orderedSamples.map(
        (sample): TelemetryPoint => [
          sample.timestamp,
          parseTelemetryValue(definition, sample.metrics[definition.key]),
        ],
      );
      const distinctValues = new Set(
        data.flatMap(([, value]) => value === null ? [] : [value]),
      );
      return distinctValues.size < 2 ? [] : [{ ...definition, data }];
    },
  );
  const connectivitySeries: ChartSeries[] = [];
  if (orderedSamples.length > 0) {
    connectivitySeries.push({
      name: 'Modem',
      data: orderedSamples.map((sample) => [
        sample.timestamp,
        typeof sample.modem_reachable === 'boolean'
          ? Number(sample.modem_reachable)
          : null,
      ]),
    });
  }

  const intervalMs = probeIntervalSeconds * 1000;
  const orderedProbes = [...probes].sort(
    (left, right) => Date.parse(left.timestamp) - Date.parse(right.timestamp),
  );
  const cycles: { timestamp: string; points: Map<string, Probe> }[] = [];
  const probeNames = new Map<string, string>();
  for (const probe of orderedProbes) {
    const key = probe.probe_name ?? probe.name;
    probeNames.set(key, probe.name);
    let cycle = cycles.at(-1);
    if (!cycle || Date.parse(probe.timestamp) - Date.parse(cycle.timestamp) > intervalMs * 0.4) {
      if (cycle && Date.parse(probe.timestamp) - Date.parse(cycle.timestamp) > intervalMs * 1.5) {
        cycles.push({
          timestamp: new Date(Date.parse(cycle.timestamp) + intervalMs).toISOString(),
          points: new Map(),
        });
      }
      cycle = { timestamp: probe.timestamp, points: new Map() };
      cycles.push(cycle);
    }
    cycle.points.set(key, probe);
  }
  for (const [key, name] of [...probeNames.entries()].sort(([a], [b]) => a.localeCompare(b))) {
    connectivitySeries.push({
      name: key === name ? `Probe: ${name}` : `Probe: ${key} (${name})`,
      data: cycles.map((cycle) => [
        cycle.points.get(key)?.timestamp ?? cycle.timestamp,
        cycle.points.has(key) ? Number(cycle.points.get(key)!.success) : null,
      ]),
    });
  }

  const markers: TimelineMarker[] = [];
  for (const incident of incidents) {
    const type = incident.incident_type
      ? incident.incident_type[0].toUpperCase() +
        incident.incident_type.slice(1)
      : 'Network';
    markers.push({
      timestamp: incident.started_at,
      kind: 'incident',
      label: `${type} incident`,
    });
    if (incident.recovered_at) {
      markers.push({
        timestamp: incident.recovered_at,
        kind: 'recovery',
        label: `${type} recovery`,
      });
    }
  }
  markers.sort(
    (left, right) => Date.parse(left.timestamp) - Date.parse(right.timestamp),
  );

  return { telemetryMetrics, connectivitySeries, markers };
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

function parseTelemetryValue(
  definition: TelemetryDefinition,
  value: unknown,
): number | null {
  let numericValue: number;
  if (isFiniteNumber(value)) {
    numericValue = value;
  } else if (typeof value === 'string') {
    const match = /^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*(dBm|dB)?\s*$/.exec(value);
    if (!match) return null;

    const expectedUnit = definition.unit === 'dBm' || definition.unit === 'dB'
      ? definition.unit
      : undefined;
    if (match[2] !== undefined && match[2] !== expectedUnit) return null;
    numericValue = Number(match[1]);
  } else {
    return null;
  }

  if (trafficRateKeys.has(definition.key)) numericValue *= 8;
  return Number.isFinite(numericValue) ? numericValue : null;
}

function percentile(sortedValues: number[], fraction: number): number {
  const position = (sortedValues.length - 1) * fraction;
  const lowerIndex = Math.floor(position);
  const upperIndex = Math.ceil(position);
  const interpolation = position - lowerIndex;
  return sortedValues[lowerIndex] +
    (sortedValues[upperIndex] - sortedValues[lowerIndex]) * interpolation;
}

function median(values: number[]): number {
  const sortedValues = [...values].sort((left, right) => left - right);
  const middle = Math.floor(sortedValues.length / 2);
  return sortedValues.length % 2 === 0
    ? (sortedValues[middle - 1] + sortedValues[middle]) / 2
    : sortedValues[middle];
}

export function buildDailyTrafficMetrics(points: TrafficPoint[]): TelemetryMetric[] {
  const definitions = [
    { key: 'traffic.daily_download', label: 'Daily download', value: 'download_bytes', partial: 'download_partial' },
    { key: 'traffic.daily_upload', label: 'Daily upload', value: 'upload_bytes', partial: 'upload_partial' },
  ] as const;
  const sorted = [...points].sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));
  return definitions.flatMap((definition) => {
    const data: TelemetryPoint[] = [];
    const partialTimestamps: string[] = [];
    let previousDay: string | null = null;
    for (const point of sorted) {
      if (previousDay !== null && previousDay !== point.day) {
        data.push([new Date(Date.parse(point.timestamp) - 1).toISOString(), null]);
      }
      data.push([point.timestamp, point[definition.value]]);
      if (point[definition.partial]) partialTimestamps.push(point.timestamp);
      previousDay = point.day;
    }
    if (!data.some(([, value]) => isFiniteNumber(value))) return [];
    return [{
      key: definition.key, label: definition.label, group: 'transfer' as const,
      unit: 'B', direction: 'higher' as const, data, partialTimestamps,
    }];
  });
}

export function normalizeTelemetryMetric(metric: TelemetryMetric): ChartSeries {
  const validValues = metric.data.flatMap(([, value]) =>
    isFiniteNumber(value) ? [value] : [],
  );
  if (validValues.length === 0) {
    return {
      name: metric.label,
      data: metric.data.map(([timestamp]) => [timestamp, null]),
    };
  }

  const sortedValues = [...validValues].sort((left, right) => left - right);
  let lowerBound = percentile(sortedValues, 0.05);
  let upperBound = percentile(sortedValues, 0.95);
  if (lowerBound === upperBound) {
    lowerBound = sortedValues[0];
    upperBound = sortedValues[sortedValues.length - 1];
  }

  const range = upperBound - lowerBound;
  return {
    name: metric.label,
    data: metric.data.map(([timestamp, value]): TelemetryPoint => {
      if (!isFiniteNumber(value)) return [timestamp, null];
      const scaled = range === 0
        ? 50
        : Math.min(100, Math.max(0, ((value - lowerBound) / range) * 100));
      return [
        timestamp,
        metric.direction === 'lower' ? 100 - scaled : scaled,
      ];
    }),
  };
}

export interface NormalizedTelemetrySeries extends ChartSeries {
  key: string;
  color: string;
}

const colors = [
  '#52d4c2',
  '#f0a85e',
  '#79a7ff',
  '#d08bff',
  '#ff7b83',
  '#70d6ff',
  '#b8e986',
];
const telemetryColors = new Map<string, string>(
  telemetryDefinitions.map((definition, index): [string, string] => [
    definition.key,
    colors[index],
  ]),
);
telemetryColors.set('traffic.daily_download', '#f4d06f');
telemetryColors.set('traffic.daily_upload', '#a0e8af');

export function buildTelemetryChartSeries(
  metrics: TelemetryMetric[],
  selectedMetricKeys: ReadonlySet<string>,
): NormalizedTelemetrySeries[] {
  return metrics
    .filter((metric) => selectedMetricKeys.has(metric.key))
    .map((metric) => ({
      key: metric.key,
      color: telemetryColors.get(metric.key) ?? colors[0],
      name: metric.label,
      data: normalizeTelemetryMetric(metric).data,
    }));
}

export function formatTelemetryValue(value: number, unit: string): string {
  const compact = (number: number): string =>
    String(Number(number.toFixed(2)));
  if (unit === 'bps') {
    if (value >= 1_000_000) return `${compact(value / 1_000_000)} Mbit/s`;
    if (value >= 1_000) return `${compact(value / 1_000)} kbit/s`;
    return `${compact(value)} b/s`;
  }
  if (unit === 'B') {
    if (value >= 1_000_000_000_000) return `${compact(value / 1_000_000_000_000)} TB`;
    if (value >= 1_000_000_000) return `${compact(value / 1_000_000_000)} GB`;
    if (value >= 1_000_000) return `${compact(value / 1_000_000)} MB`;
    if (value >= 1_000) return `${compact(value / 1_000)} kB`;
    return `${compact(value)} B`;
  }
  return unit ? `${compact(value)} ${unit}` : compact(value);
}

export function formatTrafficAmount(value: number | null, partial: boolean): string {
  if (!isFiniteNumber(value)) return 'Unavailable';
  return `${formatTelemetryValue(value, 'B')}${partial ? ' (partial)' : ''}`;
}

function classifyTrend(
  values: number[],
  direction: MetricDirection,
): MetricTrend {
  if (values.length < 10) return 'insufficient-history';

  const recentValues = values.slice(-10);
  const previousMedian = median(recentValues.slice(0, 5));
  const latestMedian = median(recentValues.slice(5));
  const adjacentDifferences = recentValues.slice(1).map(
    (value, index) => value - recentValues[index],
  );
  const differenceMedian = median(adjacentDifferences);
  const medianAbsoluteDeviation = median(
    adjacentDifferences.map((difference) =>
      Math.abs(difference - differenceMedian),
    ),
  );
  let minimumValue = Infinity;
  let maximumValue = -Infinity;
  for (const value of values) {
    minimumValue = Math.min(minimumValue, value);
    maximumValue = Math.max(maximumValue, value);
  }
  const observedRange = maximumValue - minimumValue;
  const scale = Math.max(
    1.4826 * medianAbsoluteDeviation,
    observedRange / 10,
  );
  const directionAdjustedDelta = (latestMedian - previousMedian) *
    (direction === 'higher' ? 1 : -1);
  const score = scale === 0 ? 0 : directionAdjustedDelta / scale;

  if (score >= 1.5) return 'strong-improvement';
  if (score >= 0.5) return 'improving';
  if (score > -0.5) return 'stable';
  if (score > -1.5) return 'worsening';
  return 'strong-degradation';
}

export function buildTelemetrySnapshot(
  metrics: TelemetryMetric[],
): SnapshotMetric[] {
  return metrics.flatMap((metric) => {
    const orderedPoints = [...metric.data]
      .filter(([, value]) => isFiniteNumber(value))
      .sort((left, right) => Date.parse(left[0]) - Date.parse(right[0]));
    if (orderedPoints.length === 0) return [];

    const values = orderedPoints.map(([, value]) => value as number);
    const latestValue = values[values.length - 1];
    const normalizedSeries = normalizeTelemetryMetric(metric).data;
    const latestQuality = [...normalizedSeries]
      .filter(([, value]) => isFiniteNumber(value))
      .sort((left, right) => Date.parse(left[0]) - Date.parse(right[0]))
      .at(-1)?.[1];
    if (!isFiniteNumber(latestQuality)) return [];

    return [{
      key: metric.key,
      label: metric.label,
      value: latestValue,
      timestamp: orderedPoints[orderedPoints.length - 1][0],
      unit: metric.unit,
      trend: classifyTrend(values, metric.direction),
      level: latestQuality >= 80
        ? 'above-typical'
        : latestQuality <= 20
          ? 'below-typical'
          : 'typical',
    }];
  });
}

export function isSnapshotStale(
  timestamp: string,
  latestSampleAt: string | null,
  sampleIntervalSeconds: number,
  nowMs: number,
): boolean {
  const measuredAt = Date.parse(timestamp);
  const latestAt = latestSampleAt === null ? NaN : Date.parse(latestSampleAt);
  return !Number.isFinite(measuredAt) || !Number.isFinite(latestAt) ||
    !Number.isFinite(sampleIntervalSeconds) || sampleIntervalSeconds <= 0 ||
    !Number.isFinite(nowMs) || measuredAt < latestAt ||
    nowMs - measuredAt > sampleIntervalSeconds * 2_000;
}

function localTimeLabel(value: number | string | Date): string {
  const date = value instanceof Date ? value : new Date(value);
  return date.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (character) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  })[character] ?? character);
}

function markerLines(markers: TimelineMarker[]): MarkLineComponentOption {
  return {
    silent: true,
    symbol: 'none',
    data: markers.map((marker) => ({
      name: marker.label,
      xAxis: marker.timestamp,
      lineStyle: {
        color: marker.kind === 'incident' ? '#f07878' : '#52d4c2',
        type: marker.kind === 'incident' ? 'dashed' : 'dotted',
        width: 1.5,
      },
      label: {
        show: false,
        formatter: marker.label,
      },
    })),
  };
}

function baseChartOptions(
  series: SeriesOption[],
  markers: TimelineMarker[],
  emptyText: string,
  formatTooltipValue: (
    seriesName: string,
    timestamp: string | number | Date,
    value: number,
  ) => string = (
    _seriesName,
    _timestamp,
    value,
  ) => String(value),
): EChartsOption {
  const plottedSeries =
    markers.length > 0
      ? series.map((item, index) =>
          index === 0 ? { ...item, markLine: markerLines(markers) } : item,
        )
      : series;
  return {
    animation: false,
    color: colors,
    aria: { enabled: true },
    grid: { top: 20, right: 24, bottom: 36, left: 54 },
    tooltip: {
      trigger: 'axis',
      backgroundColor: '#142338',
      borderColor: '#30435c',
      textStyle: { color: '#edf4fb' },
      axisPointer: { type: 'line', lineStyle: { color: '#7187a2' } },
      formatter: (params) => {
        if (!Array.isArray(params) || params.length === 0) return '';
        const items = params as unknown as Array<Record<string, unknown>>;
        const first = items[0];
        const axisValue = first.axisValue;
        if (
          typeof axisValue !== 'string' &&
          typeof axisValue !== 'number' &&
          !(axisValue instanceof Date)
        ) {
          return '';
        }
        const values = items
          .map((item) => {
            const pointValue = item.value;
            const value = Array.isArray(pointValue) ? pointValue[1] : pointValue;
            const seriesName =
              typeof item.seriesName === 'string' ? item.seriesName : '';
            const seriesKey =
              typeof item.seriesId === 'string' ? item.seriesId : seriesName;
            const marker = typeof item.marker === 'string' ? item.marker : '';
            return typeof value !== 'number' || !Number.isFinite(value)
              ? ''
              : `<div>${marker}${escapeHtml(seriesName)}: <strong>${escapeHtml(formatTooltipValue(seriesKey, axisValue, value))}</strong></div>`;
          })
          .filter(Boolean)
          .join('');
        return `<div>${localTimeLabel(axisValue)}</div>${values}`;
      },
    },
    xAxis: {
      type: 'time',
      axisLabel: {
        color: '#91a4bb',
        hideOverlap: true,
        formatter: (value: number | string) =>
          new Date(value).toLocaleTimeString(undefined, {
            hour: '2-digit',
            minute: '2-digit',
          }),
      },
      axisLine: { lineStyle: { color: '#30435c' } },
      splitLine: { show: false },
    },
    yAxis: {
      type: 'value',
      scale: true,
      axisLabel: { color: '#91a4bb' },
      axisLine: { show: false },
      splitLine: { lineStyle: { color: '#24364d', type: 'dashed' } },
    },
    series: plottedSeries,
    graphic: series.length
      ? []
      : [
          {
            type: 'text',
            left: 'center',
            top: 'middle',
            style: {
              text: emptyText,
              fill: '#91a4bb',
              font: '14px system-ui',
            },
          },
        ],
  };
}

export function renderDashboardCharts(
  telemetryElement: HTMLElement,
  connectivityElement: HTMLElement,
  data: DashboardChartData,
  selectedMetricKeys: ReadonlySet<string>,
): DashboardChartController {
  const telemetryChart = echarts.init(telemetryElement, undefined, { renderer: 'canvas' });
  const connectivityChart = echarts.init(connectivityElement, undefined, {
    renderer: 'canvas',
  });
  let highlightedKey: string | null = null;
  let latestData = data;
  let latestSelectedKeys = selectedMetricKeys;

  const setOptions = (
    chartData: DashboardChartData,
    selectedKeys: ReadonlySet<string>,
  ): void => {
    const telemetryMetricsByKey = new Map(
      chartData.telemetryMetrics.map((metric) => [metric.key, metric]),
    );
    const telemetrySeries: SeriesOption[] = buildTelemetryChartSeries(
      chartData.telemetryMetrics,
      selectedKeys,
    ).map((series) => ({
      ...series,
      id: series.key,
      type: 'line',
      showSymbol: false,
      connectNulls: false,
      smooth: 0.18,
      lineStyle: telemetryLineStyle(series.key, highlightedKey, series.color),
      itemStyle: { color: series.color },
    }));
    const reachabilityLanes = buildReachabilityLanes(chartData.connectivitySeries);
    const connectivitySeries: SeriesOption[] = reachabilityLanes.map(
      (lane, index) => ({
        name: lane.name,
        type: 'line',
        step: 'end',
        showSymbol: false,
        connectNulls: false,
        lineStyle: { width: 12 },
        itemStyle: { color: lane.color },
        data: lane.data,
        markLine: index === 0 ? markerLines(chartData.markers) : undefined,
      }),
    );
    const telemetryOptions = baseChartOptions(
      telemetrySeries,
      chartData.markers,
      'No selected telemetry metrics for this range',
      (key, timestamp, normalizedValue) => {
        const metric = telemetryMetricsByKey.get(key);
        if (!metric) return String(normalizedValue);
        const timestampMs = timestamp instanceof Date
          ? timestamp.getTime()
          : typeof timestamp === 'number'
            ? timestamp
            : Date.parse(timestamp);
        const point = metric.data.find(
          ([pointTimestamp]) => Date.parse(pointTimestamp) === timestampMs,
        );
        const rawValue = point?.[1];
        if (!isFiniteNumber(rawValue)) return String(normalizedValue);
        const partial = metric.partialTimestamps?.some(
          (pointTimestamp) => Date.parse(pointTimestamp) === timestampMs,
        );
        return `${formatTelemetryValue(rawValue, metric.unit)}${partial ? ' (partial)' : ''}`;
      },
    );
    telemetryChart.setOption({
      ...telemetryOptions,
      yAxis: {
        type: 'value',
        min: 0,
        max: 100,
        interval: 20,
        name: 'Relative level (0–100)',
        nameLocation: 'middle',
        nameGap: 38,
        nameTextStyle: { color: '#91a4bb' },
        axisLabel: { color: '#91a4bb' },
        axisLine: { show: false },
        splitLine: { lineStyle: { color: '#24364d', type: 'dashed' } },
      },
    }, { notMerge: true });
    connectivityChart.setOption({
      ...baseChartOptions(
        connectivitySeries,
        chartData.markers,
        'No connectivity history for this range',
        () => 'Reachable',
      ),
      grid: { top: 34, right: 24, bottom: 36, left: 140 },
      legend: {
        show: connectivitySeries.length > 1,
        top: 0,
        right: 16,
        textStyle: { color: '#91a4bb' },
      },
      yAxis: {
        type: 'value',
        min: -0.5,
        max: Math.max(reachabilityLanes.length - 0.5, 0.5),
        interval: 1,
        inverse: true,
        axisLabel: {
          color: '#91a4bb',
          width: 108,
          overflow: 'truncate',
          formatter: (value: number) => reachabilityLanes[value]?.name ?? '',
        },
        axisLine: { show: false },
        axisTick: { show: false },
        splitLine: { show: false },
      },
    }, { notMerge: true });
  };
  setOptions(data, selectedMetricKeys);

  let resizeFrame: number | undefined;
  let disposed = false;
  function scheduleResize(): void {
    if (resizeFrame !== undefined) return;
    resizeFrame = window.requestAnimationFrame(() => {
      resizeFrame = undefined;
      if (disposed) return;
      telemetryChart.resize();
      connectivityChart.resize();
    });
  }
  const resizeObserver = new ResizeObserver(() => {
    scheduleResize();
  });
  resizeObserver.observe(telemetryElement);
  resizeObserver.observe(connectivityElement);
  window.addEventListener('resize', scheduleResize);

  return {
    update(chartData, selectedKeys) {
      latestData = chartData;
      latestSelectedKeys = selectedKeys;
      setOptions(chartData, selectedKeys);
    },
    highlight(key) {
      highlightedKey = key && latestSelectedKeys.has(key) ? key : null;
      setOptions(latestData, latestSelectedKeys);
    },
    dispose() {
      disposed = true;
      resizeObserver.disconnect();
      window.removeEventListener('resize', scheduleResize);
      if (resizeFrame !== undefined) {
        window.cancelAnimationFrame(resizeFrame);
        resizeFrame = undefined;
      }
      telemetryChart.dispose();
      connectivityChart.dispose();
    },
  };
}
