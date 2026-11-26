import { describe, expect, it } from 'vitest';

import { buildReachabilityLanes, transformDashboardData, type ChartSeries } from '../../frontend/src/charts';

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

  it('keeps missing and string-valued metrics as gaps while preserving numeric values', () => {
    const result = transformDashboardData(
      [
        {
          timestamp: '2026-11-25T10:00:00Z',
          modem_reachable: true,
          metrics: {
            'device.signal.rsrp': -91,
            'device.signal.rsrq': '-12',
          },
        },
        {
          timestamp: '2026-11-25T10:05:00Z',
          modem_reachable: false,
          metrics: {
            'device.signal.rsrp': null,
            'device.signal.rsrq': -10,
          },
        },
        {
          timestamp: '2026-11-25T10:10:00Z',
          modem_reachable: true,
          metrics: {
            'device.signal.rsrp': -86,
            'device.signal.sinr': 0,
          },
        },
      ],
      [],
    );

    expect(result.radioSeries).toEqual([
      {
        name: 'device.signal.rsrp',
        data: [
          ['2026-11-25T10:00:00Z', -91],
          ['2026-11-25T10:05:00Z', null],
          ['2026-11-25T10:10:00Z', -86],
        ],
      },
      {
        name: 'device.signal.rsrq',
        data: [
          ['2026-11-25T10:00:00Z', null],
          ['2026-11-25T10:05:00Z', -10],
          ['2026-11-25T10:10:00Z', null],
        ],
      },
      {
        name: 'device.signal.sinr',
        data: [
          ['2026-11-25T10:00:00Z', null],
          ['2026-11-25T10:05:00Z', null],
          ['2026-11-25T10:10:00Z', 0],
        ],
      },
    ]);
    expect(result.radioSeries[0].data[1][1]).toBeNull();
    expect(result.radioSeries[0].data[1][1]).not.toBe(0);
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
});
