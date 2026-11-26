import { describe, expect, it } from 'vitest';
import { availableRanges, selectDefaultRange, rangeBounds } from '../../frontend/src/ranges';

describe('retention-aware ranges', () => {
  it('uses a safe default and disables oversized presets for one-day retention', () => {
    expect(availableRanges(1)).toEqual([1, 6]);
    expect(selectDefaultRange(1)).toBe(6);
    const end = new Date('2026-11-25T10:00:00Z');
    const [start] = rangeBounds(24, 1, end);
    expect(end.getTime() - start.getTime()).toBeLessThan(24 * 60 * 60 * 1000);
    expect(start.getTime()).toBeLessThan(end.getTime());
  });

  it('keeps the normal 24-hour default when retention allows it', () => {
    expect(selectDefaultRange(90)).toBe(24);
    expect(availableRanges(90)).toEqual([1, 6, 24, 168, 720]);
  });
});
