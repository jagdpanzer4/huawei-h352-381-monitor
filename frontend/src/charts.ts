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
import type { Incident, Probe, Sample } from './api';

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
}

export interface SnapshotMetric {
  key: string;
  label: string;
  value: number;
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
  const observedRange = Math.max(...recentValues) - Math.min(...recentValues);
  const scale = Math.max(
    1.4826 * medianAbsoluteDeviation,
    observedRange / 10,
  );
  let delta = latestMedian - previousMedian;
  if (delta === 0) {
    // A repeated step at the end can be hidden by the five-sample medians.
    const recentPairMedian = median(recentValues.slice(-2));
    const precedingMedian = median(recentValues.slice(0, -2));
    if (recentPairMedian !== precedingMedian) {
      delta = recentPairMedian - precedingMedian;
    }
  }
  const directionAdjustedDelta = delta *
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

const colors = ['#52d4c2', '#f0a85e', '#79a7ff', '#d08bff', '#ff7b83'];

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
  formatTooltipValue: (seriesName: string, value: number) => string = (
    _seriesName,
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
            const marker = typeof item.marker === 'string' ? item.marker : '';
            return typeof value !== 'number' || !Number.isFinite(value)
              ? ''
              : `<div>${marker}${escapeHtml(seriesName)}: <strong>${escapeHtml(formatTooltipValue(seriesName, value))}</strong></div>`;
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
  radioElement: HTMLElement,
  connectivityElement: HTMLElement,
  data: DashboardChartData,
): () => void {
  const radioChart = echarts.init(radioElement, undefined, { renderer: 'canvas' });
  const connectivityChart = echarts.init(connectivityElement, undefined, {
    renderer: 'canvas',
  });

  const radioSeries: SeriesOption[] = data.telemetryMetrics.map(
    (metric, index) => ({
      ...normalizeTelemetryMetric(metric),
      name: metric.label,
      type: 'line',
      showSymbol: false,
      connectNulls: false,
      smooth: 0.18,
      lineStyle: { width: 2 },
      itemStyle: { color: colors[index % colors.length] },
    }),
  );
  const reachabilityLanes = buildReachabilityLanes(data.connectivitySeries);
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
      markLine: index === 0 ? markerLines(data.markers) : undefined,
    }),
  );

  radioChart.setOption(
    baseChartOptions(
      radioSeries,
      data.markers,
      'No variable telemetry for this range',
    ),
  );
  connectivityChart.setOption({
    ...baseChartOptions(
      connectivitySeries,
      data.markers,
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
  });

  const resizeObserver = new ResizeObserver(() => {
    radioChart.resize();
    connectivityChart.resize();
  });
  resizeObserver.observe(radioElement);
  resizeObserver.observe(connectivityElement);

  return () => {
    resizeObserver.disconnect();
    radioChart.dispose();
    connectivityChart.dispose();
  };
}
