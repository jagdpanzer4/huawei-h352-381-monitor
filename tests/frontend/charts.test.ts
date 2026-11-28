import { describe, expect, it } from 'vitest';

import {
  buildReachabilityLanes,
  buildTelemetrySnapshot,
  isSnapshotStale,
  buildTelemetryChartSeries,
  formatTelemetryValue,
  telemetryLineStyle,
  formatDeviceUptime,
  buildDailyTrafficMetrics,
  formatTrafficAmount,
  normalizeTelemetryMetric,
  transformDashboardData,
  type ChartSeries,
  type TelemetryMetric,
  type TelemetryPoint,
} from '../../frontend/src/charts';

describe('radio snapshot freshness', () => {
  const metric: TelemetryMetric = {
    key: 'device.signal.rsrp', label: 'RSRP', group: 'radio',
    unit: 'dBm', direction: 'higher',
    data: [
      ['2026-11-28T10:18:00Z', -95],
      ['2026-11-28T10:19:00Z', null],
    ],
  };

  it('keeps the timestamp of the last valid radio reading', () => {
    const snapshot = buildTelemetrySnapshot([metric])[0];
    expect(snapshot.value).toBe(-95);
    expect(snapshot.timestamp).toBe('2026-11-28T10:18:00Z');
  });

  it('marks a value stale when the latest sample lacks it', () => {
    const snapshot = buildTelemetrySnapshot([metric])[0];
    expect(isSnapshotStale(snapshot.timestamp, '2026-11-28T10:19:00Z', 60,
      Date.parse('2026-11-28T10:19:30Z'))).toBe(true);
  });

  it('marks old, missing or invalid timestamps stale, but respects the interval boundary', () => {
    const timestamp = '2026-11-28T10:18:00Z';
    const now = Date.parse(timestamp);
    expect(isSnapshotStale(timestamp, timestamp, 60, now + 120_000)).toBe(false);
    expect(isSnapshotStale(timestamp, timestamp, 60, now + 120_001)).toBe(true);
    expect(isSnapshotStale(timestamp, null, 60, now)).toBe(true);
    expect(isSnapshotStale(timestamp, 'invalid', 60, now)).toBe(true);
    expect(isSnapshotStale('invalid', timestamp, 60, now)).toBe(true);
  });
});

describe('daily traffic volume', () => {
  it('creates download and upload series, preserves partial state and breaks at midnight', () => {
    const metrics = buildDailyTrafficMetrics([
      { timestamp: '2026-11-25T22:59:30Z', day: '2026-11-25',
        download_bytes: 800, upload_bytes: 100, download_partial: false, upload_partial: false },
      { timestamp: '2026-11-25T23:00:30Z', day: '2026-11-26',
        download_bytes: 20, upload_bytes: 5, download_partial: true, upload_partial: false },
    ]);
    expect(metrics.map((metric) => metric.label)).toEqual(['Daily download', 'Daily upload']);
    expect(metrics[0].data.map(([, value]) => value)).toEqual([800, null, 20]);
    expect(metrics[0].partialTimestamps).toContain('2026-11-25T23:00:30Z');
    expect(formatTelemetryValue(2_500_000_000, 'B')).toBe('2.5 GB');
    expect(formatTelemetryValue(750_000, 'B')).toBe('750 kB');
    expect(formatTrafficAmount(1500000, true)).toBe('1.5 MB (partial)');
    expect(formatTrafficAmount(null, true)).toBe('Unavailable');
  });
});

describe('device uptime and telemetry emphasis', () => {
  it('formats valid seconds without confusing uptime with connection time', () => {
    expect(formatDeviceUptime('80617')).toBe('22 h 23 min');
    expect(formatDeviceUptime(null)).toBe('Unavailable');
    expect(formatDeviceUptime('-1')).toBe('Unavailable');
    expect(formatDeviceUptime('not available')).toBe('Unavailable');
  });

  it('uses thin lines and highlights the hovered series', () => {
    expect(telemetryLineStyle('a', 'a', '#123456')).toEqual({ width: 1, color: '#ff3b4f', opacity: 1 });
    expect(telemetryLineStyle('b', 'a', '#abcdef')).toEqual({ width: 1, color: '#abcdef', opacity: 0.25 });
    expect(telemetryLineStyle('b', null, '#abcdef')).toEqual({ width: 1, color: '#abcdef', opacity: 1 });
  });
});

describe('transformDashboardData', () => {
  it('maps each source to a colored lane and turns failures and missing readings into gaps', () => {
    const timestamp1 = '2026-11-25T10:00:00Z';
    const timestamp2 = '2026-11-25T10:00:15Z';
    const timestamp3 = '2026-11-25T10:00:30Z';

    const probeTwo: ChartSeries = {
      name: 'Probe: probe-2 (www.cloudflare.com)',
      data: [[timestamp1, 0], [timestamp2, 1], [timestamp3, 1]],
    };
    const series: ChartSeries[] = [
      {
        name: 'Modem',
        data: [[timestamp1, 1], [timestamp2, 0], [timestamp3, 1]],
      },
      {
        name: 'Probe: probe-1 (www.google.com)',
        data: [[timestamp1, 1], [timestamp2, 0], [timestamp3, null]],
      },
      probeTwo,
    ];
    const lanes = buildReachabilityLanes(series);

    expect(lanes).toEqual([
      {
        name: 'Modem',
        color: '#f0a85e',
        data: [[timestamp1, 0], [timestamp2, null], [timestamp3, 0]],
      },
      {
        name: 'Probe: probe-1 (www.google.com)',
        color: '#52b99c',
        data: [[timestamp1, 1], [timestamp2, null], [timestamp3, null]],
      },
      {
        name: 'Probe: probe-2 (www.cloudflare.com)',
        color: '#a58bd8',
        data: [[timestamp1, null], [timestamp2, 2], [timestamp3, 2]],
      },
    ]);
    expect(new Set(lanes.map((lane) => lane.color)).size).toBe(3);
    expect(buildReachabilityLanes([probeTwo])[0].color).toBe(lanes[2].color);
  });

  it('resolves probe color collisions while preserving colors across ranges and subsets', () => {
    const probeOne: ChartSeries = { name: 'Probe: probe-1 (one.example)', data: [['2026-11-25T10:00:00Z', 1]] };
    const probeFive: ChartSeries = { name: 'Probe: probe-5 (five.example)', data: [['2026-11-25T10:00:00Z', 1]] };
    const fiveAlone = buildReachabilityLanes([probeFive])[0].color;
    const together = buildReachabilityLanes([
      { name: 'Modem', data: [] },
      probeOne,
      probeFive,
    ]);

    expect(together[0].color).toBe('#f0a85e');
    expect(together[1].color).not.toBe(together[2].color);
    expect(together[2].color).toBe(fiveAlone);
    expect(buildReachabilityLanes([
      { ...probeFive, data: [['2026-11-26T10:00:00Z', 0]] },
    ])[0].color).toBe(fiveAlone);
    expect(buildReachabilityLanes([
      { ...probeOne, name: 'Probe: probe-1 (new.example)' },
    ])[0].color).toBe(together[1].color);
    expect(buildReachabilityLanes([probeFive, probeOne]).map((lane) => lane.color))
      .toEqual([together[2].color, together[1].color]);
  });

  it('assigns distinct colors beyond the initial palette', () => {
    const probes = Array.from({ length: 20 }, (_, index): ChartSeries => ({
      name: `Probe: additional-${index}`,
      data: [],
    }));
    const colors = buildReachabilityLanes(probes).map((lane) => lane.color);
    expect(new Set(colors).size).toBe(probes.length);
    expect(buildReachabilityLanes([probes[19]])[0].color).toBe(colors[19]);
  });

  it('parses only eligible varying scalar telemetry and converts transfer rates to bits per second', () => {
    const result = transformDashboardData(
      [
        {
          timestamp: '2026-11-25T10:00:00Z',
          modem_reachable: true,
          metrics: {
            'device.signal.rsrp': '-100 dBm',
            'device.signal.rsrq': null,
            'device.signal.rssi': '-70 dBm',
            'device.signal.sinr': true,
            'device.signal.cqi0': '7',
            'device.signal.band': 'B3',
            'device.signal.txpower': '10 dBm / 20 dBm',
            'monitoring.traffic_statistics.CurrentDownloadRate': '10',
            'monitoring.traffic_statistics.CurrentUploadRate': 5,
          },
        },
        {
          timestamp: '2026-11-25T10:05:00Z',
          modem_reachable: false,
          metrics: {
            'device.signal.rsrp': null,
            'device.signal.rsrq': null,
            'device.signal.rssi': '-70 dBm',
            'device.signal.sinr': 'not numeric',
            'device.signal.cqi0': 7,
            'device.signal.band': 'B7',
            'device.signal.txpower': '12 + 18',
            'monitoring.traffic_statistics.CurrentDownloadRate': 15,
            'monitoring.traffic_statistics.CurrentUploadRate': '7',
          },
        },
        {
          timestamp: '2026-11-25T10:10:00Z',
          modem_reachable: true,
          metrics: {
            'device.signal.rsrp': '-80 dBm',
            'device.signal.rsrq': null,
            'device.signal.rssi': null,
            'device.signal.sinr': 'bad',
            'device.signal.cqi0': 7,
            'device.signal.band': 'B3',
            'device.signal.txpower': '14 + 19',
            'monitoring.traffic_statistics.CurrentDownloadRate': '20',
            'monitoring.traffic_statistics.CurrentUploadRate': 10,
          },
        },
      ],
      [],
    );

    expect(result.telemetryMetrics).toEqual([
      {
        key: 'device.signal.rsrp',
        label: 'RSRP',
        group: 'radio',
        unit: 'dBm',
        direction: 'higher',
        data: [
          ['2026-11-25T10:00:00Z', -100],
          ['2026-11-25T10:05:00Z', null],
          ['2026-11-25T10:10:00Z', -80],
        ],
      },
      {
        key: 'monitoring.traffic_statistics.CurrentDownloadRate',
        label: 'Download',
        group: 'transfer',
        unit: 'bps',
        direction: 'higher',
        data: [
          ['2026-11-25T10:00:00Z', 80],
          ['2026-11-25T10:05:00Z', 120],
          ['2026-11-25T10:10:00Z', 160],
        ],
      },
      {
        key: 'monitoring.traffic_statistics.CurrentUploadRate',
        label: 'Upload',
        group: 'transfer',
        unit: 'bps',
        direction: 'higher',
        data: [
          ['2026-11-25T10:00:00Z', 40],
          ['2026-11-25T10:05:00Z', 56],
          ['2026-11-25T10:10:00Z', 80],
        ],
      },
    ]);
    expect(result.telemetryMetrics[0].data[1][1]).toBeNull();
    expect(result.telemetryMetrics.some((metric) => metric.key === 'device.signal.rsrq')).toBe(false);
    expect(result.telemetryMetrics.some((metric) => metric.key === 'device.signal.rssi')).toBe(false);
    expect(result.telemetryMetrics.some((metric) => metric.key === 'device.signal.sinr')).toBe(false);
    expect(result.telemetryMetrics.some((metric) => metric.key === 'device.signal.cqi0')).toBe(false);
    expect(result.telemetryMetrics.some((metric) => metric.key === 'device.signal.band')).toBe(false);
    expect(result.telemetryMetrics.some((metric) => metric.key === 'device.signal.txpower')).toBe(false);
  });

  it('emits distinct incident and recovery markers at their recorded times', () => {
    const result = transformDashboardData(
      [
        {
          timestamp: '2026-11-25T10:00:00Z',
          modem_reachable: true,
          metrics: {},
        },
      ],
      [
        {
          id: 1,
          started_at: '2026-11-25T10:02:00Z',
          recovered_at: '2026-11-25T10:09:00Z',
          incident_type: 'internet',
        },
        {
          id: 2,
          started_at: '2026-11-25T10:11:00Z',
          recovered_at: null,
          incident_type: 'modem',
        },
      ],
    );

    expect(result.markers).toEqual([
      {
        timestamp: '2026-11-25T10:02:00Z',
        kind: 'incident',
        label: 'Internet incident',
      },
      {
        timestamp: '2026-11-25T10:09:00Z',
        kind: 'recovery',
        label: 'Internet recovery',
      },
      {
        timestamp: '2026-11-25T10:11:00Z',
        kind: 'incident',
        label: 'Modem incident',
      },
    ]);
  });

  it('graphs each probe independently from modem samples and preserves missing cycles', () => {
    const result = transformDashboardData(
      [
        {
          timestamp: '2026-11-25T10:00:00Z',
          modem_reachable: true,
          metrics: { 'monitoring.status.internet_available': true },
        },
        {
          timestamp: '2026-11-25T10:05:00Z',
          modem_reachable: false,
          metrics: { 'monitoring.status.internet_available': true },
        },
      ],
      [],
      [
        { timestamp: '2026-11-25T10:05:00Z', name: 'probe-a', success: false, error: 'probe failed' },
        { timestamp: '2026-11-25T10:00:00Z', name: 'probe-b', success: false, error: null },
        { timestamp: '2026-11-25T10:00:00Z', name: 'probe-a', success: true, error: null },
      ],
      300,
    );

    expect(result.connectivitySeries).toEqual([
      {
        name: 'Modem',
        data: [
          ['2026-11-25T10:00:00Z', 1],
          ['2026-11-25T10:05:00Z', 0],
        ],
      },
      {
        name: 'Probe: probe-a',
        data: [
          ['2026-11-25T10:00:00Z', 1],
          ['2026-11-25T10:05:00Z', 0],
        ],
      },
      {
        name: 'Probe: probe-b',
        data: [
          ['2026-11-25T10:00:00Z', 0],
          ['2026-11-25T10:05:00Z', null],
        ],
      },
    ]);
  });

  it('displays probe history even when no modem samples are available', () => {
    const result = transformDashboardData([], [], [
      { timestamp: '2026-11-25T10:00:00Z', name: 'probe-a', success: false, error: 'probe failed' },
    ]);

    expect(result.connectivitySeries).toEqual([
      { name: 'Probe: probe-a', data: [['2026-11-25T10:00:00Z', 0]] },
    ]);
  });

  it('inserts a gap for a missing shared cycle but tolerates polling jitter', () => {
    const result = transformDashboardData([], [], [
      { timestamp: '2026-11-25T10:00:00Z', name: 'one.example', probe_name: 'probe-1', success: true, error: null },
      { timestamp: '2026-11-25T10:00:00Z', name: 'two.example', probe_name: 'probe-2', success: true, error: null },
      { timestamp: '2026-11-25T10:00:30Z', name: 'one.example', probe_name: 'probe-1', success: false, error: null },
      { timestamp: '2026-11-25T10:00:30Z', name: 'two.example', probe_name: 'probe-2', success: true, error: null },
      { timestamp: '2026-11-25T10:00:46Z', name: 'one.example', probe_name: 'probe-1', success: true, error: null },
      { timestamp: '2026-11-25T10:00:46Z', name: 'two.example', probe_name: 'probe-2', success: true, error: null },
    ], 15);

    expect(result.connectivitySeries[0].data).toEqual([
      ['2026-11-25T10:00:00Z', 1],
      ['2026-11-25T10:00:15.000Z', null],
      ['2026-11-25T10:00:30Z', 0],
      ['2026-11-25T10:00:46Z', 1],
    ]);
    expect(result.connectivitySeries[1].data[1][1]).toBeNull();
  });

  it('separates stable probe identities sharing the same hostname', () => {
    const result = transformDashboardData([], [], [
      { timestamp: '2026-11-25T10:00:00Z', name: 'shared.example', probe_name: 'probe-1', success: true, error: null },
      { timestamp: '2026-11-25T10:00:00Z', name: 'shared.example', probe_name: 'probe-2', success: false, error: null },
    ], 15);

    expect(result.connectivitySeries).toEqual([
      { name: 'Probe: probe-1 (shared.example)', data: [['2026-11-25T10:00:00Z', 1]] },
      { name: 'Probe: probe-2 (shared.example)', data: [['2026-11-25T10:00:00Z', 0]] },
    ]);
  });

  it('groups small inter-probe timing jitter without introducing a missing reading', () => {
    const result = transformDashboardData([], [], [
      { timestamp: '2026-11-25T10:00:00Z', name: 'one', probe_name: 'probe-1', success: true, error: null },
      { timestamp: '2026-11-25T10:00:01Z', name: 'two', probe_name: 'probe-2', success: true, error: null },
      { timestamp: '2026-11-25T10:00:16Z', name: 'one', probe_name: 'probe-1', success: true, error: null },
      { timestamp: '2026-11-25T10:00:17Z', name: 'two', probe_name: 'probe-2', success: true, error: null },
    ], 15);
    expect(result.connectivitySeries.map((series) => series.data.map((point) => point[1])))
      .toEqual([[1, 1], [1, 1]]);
  });

  it('normalizes telemetry to a relative scale while preserving gaps and reversing lower-is-better metrics', () => {
    const metric: TelemetryMetric = {
      key: 'device.signal.rsrp',
      label: 'RSRP',
      group: 'radio',
      unit: 'dBm',
      direction: 'higher',
      data: [
        ['2026-11-26T10:00:00Z', 10],
        ['2026-11-26T10:01:00Z', null],
        ['2026-11-26T10:02:00Z', 20],
        ['2026-11-26T10:03:00Z', 30],
      ],
    };
    expect(normalizeTelemetryMetric(metric).data.map(([, value]) => value))
      .toEqual([0, null, 50, 100]);
    expect(normalizeTelemetryMetric({ ...metric, direction: 'lower' }).data.map(([, value]) => value))
      .toEqual([100, null, 50, 0]);
  });

  it('builds a normalized chart series only for selected telemetry keys', () => {
    const radio: TelemetryMetric = {
      key: 'device.signal.rsrp',
      label: 'RSRP',
      group: 'radio',
      unit: 'dBm',
      direction: 'higher',
      data: [
        ['2026-11-26T10:00:00Z', -100],
        ['2026-11-26T10:01:00Z', null],
        ['2026-11-26T10:02:00Z', -80],
      ],
    };
    const transfer: TelemetryMetric = {
      ...radio,
      key: 'monitoring.traffic_statistics.CurrentDownloadRate',
      label: 'Download',
      group: 'transfer',
      unit: 'bps',
      data: [
        ['2026-11-26T10:00:00Z', 100],
        ['2026-11-26T10:01:00Z', 200],
        ['2026-11-26T10:02:00Z', 300],
      ],
    };

    expect(buildTelemetryChartSeries([radio, transfer], new Set([transfer.key])))
      .toEqual([{
        key: transfer.key,
        color: '#70d6ff',
        name: 'Download',
        data: [
          ['2026-11-26T10:00:00Z', 0],
          ['2026-11-26T10:01:00Z', 50],
          ['2026-11-26T10:02:00Z', 100],
        ],
      }]);
  });

  it('assigns every registered telemetry metric a distinct stable color', () => {
    const metrics = transformDashboardData(
      [
        {
          timestamp: '2026-11-26T10:00:00Z',
          modem_reachable: true,
          metrics: {
            'device.signal.rsrp': -100,
            'device.signal.rsrq': -10,
            'device.signal.rssi': -70,
            'device.signal.sinr': 5,
            'device.signal.cqi0': 7,
            'monitoring.traffic_statistics.CurrentDownloadRate': 10,
            'monitoring.traffic_statistics.CurrentUploadRate': 5,
          },
        },
        {
          timestamp: '2026-11-26T10:01:00Z',
          modem_reachable: true,
          metrics: {
            'device.signal.rsrp': -90,
            'device.signal.rsrq': -9,
            'device.signal.rssi': -60,
            'device.signal.sinr': 6,
            'device.signal.cqi0': 8,
            'monitoring.traffic_statistics.CurrentDownloadRate': 15,
            'monitoring.traffic_statistics.CurrentUploadRate': 7,
          },
        },
      ],
      [],
    ).telemetryMetrics;
    const allSeries = buildTelemetryChartSeries(
      metrics,
      new Set(metrics.map((metric) => metric.key)),
    );

    expect(allSeries).toHaveLength(7);
    expect(new Set(allSeries.map((series) => series.color)).size).toBe(7);

    const selectedKeys = new Set(metrics.slice(2, 6).map((metric) => metric.key));
    const subsetSeries = buildTelemetryChartSeries(metrics, selectedKeys);
    expect(subsetSeries.map(({ key, color }) => [key, color]))
      .toEqual(allSeries
        .filter((series) => selectedKeys.has(series.key))
        .map(({ key, color }) => [key, color]));
  });

  it('formats radio units and transfer rates using base-1000 display units', () => {
    expect(formatTelemetryValue(-87.25, 'dBm')).toBe('-87.25 dBm');
    expect(formatTelemetryValue(0, '')).toBe('0');
    expect(formatTelemetryValue(840, 'bps')).toBe('840 b/s');
    expect(formatTelemetryValue(1250, 'bps')).toBe('1.25 kbit/s');
    expect(formatTelemetryValue(2500000, 'bps')).toBe('2.5 Mbit/s');
  });

  it('classifies trend direction using recent and preceding five-value medians', () => {
    const trendMetric = (values: number[]): TelemetryMetric => ({
      key: 'device.signal.rsrp',
      label: 'RSRP',
      group: 'radio',
      unit: 'dBm',
      direction: 'higher',
      data: values.map((value, index): TelemetryPoint => [
        new Date(Date.UTC(2026, 10, 26, 10, index)).toISOString(),
        value,
      ]),
    });

    expect(buildTelemetrySnapshot([
      trendMetric([0, 0, 0, 0, 0, 0, 0, 10, 10, 10]),
    ])[0].trend).toBe('strong-improvement');
    expect(buildTelemetrySnapshot([
      trendMetric([10, 10, 10, 10, 10, 10, 10, 0, 0, 0]),
    ])[0].trend).toBe('strong-degradation');
    expect(buildTelemetrySnapshot([{
      ...trendMetric([0, 0, 0, 0, 0, 0, 0, 10, 10, 10]),
      direction: 'lower',
    }])[0].trend).toBe('strong-degradation');
    expect(buildTelemetrySnapshot([trendMetric([0, 0, 0, 0, 0, 0, 0, 10, 10])])[0].trend)
      .toBe('insufficient-history');
    expect(buildTelemetrySnapshot([trendMetric(Array(10).fill(4))])[0].trend)
      .toBe('stable');
    expect(buildTelemetrySnapshot([trendMetric([0, 0, 0, 0, 0, 0, 0, 10, 10, 10])])[0].value)
      .toBe(10);
    expect(buildTelemetrySnapshot([
      trendMetric([0, 0, 0, 0, 0, 0, 0, 0, 10, 10]),
    ])[0].trend).toBe('stable');
    expect(buildTelemetrySnapshot([
      trendMetric([1000, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 10, 10, 10]),
    ])[0].trend).toBe('stable');
  });

  it('labels relative levels at the direction-adjusted quality thresholds', () => {
    const makeMetric = (
      last: number,
      direction: TelemetryMetric['direction'] = 'higher',
    ): TelemetryMetric => ({
      key: 'device.signal.rsrp',
      label: 'RSRP',
      group: 'radio',
      unit: 'dBm',
      direction,
      data: [0, 0, 25, 50, 75, 100, 100, 100, last].map(
        (value, index): TelemetryPoint => [
          new Date(Date.UTC(2026, 10, 26, 10, index)).toISOString(),
          value,
        ],
      ),
    });

    expect(buildTelemetrySnapshot([makeMetric(80)])[0].level).toBe('above-typical');
    expect(buildTelemetrySnapshot([makeMetric(20)])[0].level).toBe('below-typical');
    expect(buildTelemetrySnapshot([makeMetric(20, 'lower')])[0].level).toBe('above-typical');
  });
});
