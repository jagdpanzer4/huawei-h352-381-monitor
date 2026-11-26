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

  it('keeps modem and historical internet reachability distinct', () => {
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
          metrics: { 'monitoring.status.internet_available': false },
        },
      ],
      [],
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
        name: 'Internet',
        data: [
          ['2026-11-25T10:00:00Z', 1],
          ['2026-11-25T10:05:00Z', 0],
        ],
      },
    ]);
  });
});
