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

type Point = [string, number | null];

export interface ChartSeries {
  name: string;
  data: Point[];
}

export interface TimelineMarker {
  timestamp: string;
  kind: 'incident' | 'recovery';
  label: string;
}

export interface DashboardChartData {
  radioSeries: ChartSeries[];
  connectivitySeries: ChartSeries[];
  markers: TimelineMarker[];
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
  const signalKeys = new Set<string>();

  for (const sample of orderedSamples) {
    for (const [key, value] of Object.entries(sample.metrics)) {
      if (key.startsWith('device.signal.') && isFiniteNumber(value)) {
        signalKeys.add(key);
      }
    }
  }

  const radioSeries = [...signalKeys].sort().map((name) => ({
    name,
    data: orderedSamples.map(
      (sample): Point => [
        sample.timestamp,
        isFiniteNumber(sample.metrics[name]) ? sample.metrics[name] : null,
      ],
    ),
  }));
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

  return { radioSeries, connectivitySeries, markers };
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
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
              : `<div>${marker}${escapeHtml(seriesName)}: <strong>${value}</strong></div>`;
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

  const radioSeries: SeriesOption[] = data.radioSeries.map(
    (series, index) => ({
      name: series.name,
      type: 'line',
      showSymbol: false,
      connectNulls: false,
      smooth: 0.18,
      lineStyle: { width: 2 },
      itemStyle: { color: colors[index % colors.length] },
      data: series.data,
    }),
  );
  const connectivitySeries: SeriesOption[] =
    data.connectivitySeries.map((series, index) => ({
      name: series.name,
      type: 'line',
      step: 'end',
      showSymbol: false,
      connectNulls: false,
      lineStyle: { width: 2.5 },
      data: series.data,
      itemStyle: {
        color: series.name === 'Modem' ? '#79a7ff' : colors[index % colors.length],
      },
      markLine: index === 0 ? markerLines(data.markers) : undefined,
    }));

  radioChart.setOption(
    baseChartOptions(
      radioSeries,
      data.markers,
      'No numeric radio telemetry for this range',
    ),
  );
  connectivityChart.setOption({
    ...baseChartOptions(
      connectivitySeries,
      data.markers,
      'No connectivity history for this range',
    ),
    legend: {
      show: connectivitySeries.length > 1,
      top: 0,
      right: 16,
      textStyle: { color: '#91a4bb' },
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: 1,
      interval: 1,
      axisLabel: {
        color: '#91a4bb',
        formatter: (value: number) => (value === 1 ? 'Online' : 'Offline'),
      },
      axisLine: { show: false },
      splitLine: { lineStyle: { color: '#24364d', type: 'dashed' } },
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
