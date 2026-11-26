import { describe, expect, it } from 'vitest';

import { transformDashboardData } from '../../frontend/src/charts';

describe('transformDashboardData', () => {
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
