const HOUR_MS = 60 * 60 * 1000;
const SAFETY_MS = 60 * 1000;
export const RANGE_HOURS = [1, 6, 24, 168, 720] as const;

function maxDuration(retentionDays: number): number {
  return Math.max(1, retentionDays * 24 * HOUR_MS - SAFETY_MS);
}

export function availableRanges(retentionDays: number): number[] {
  return RANGE_HOURS.filter((hours) => hours * HOUR_MS <= maxDuration(retentionDays));
}

export function selectDefaultRange(retentionDays: number): number {
  return availableRanges(retentionDays).filter((hours) => hours <= 24).at(-1) ?? 1;
}

export function rangeBounds(
  hours: number,
  retentionDays: number,
  end = new Date(),
): [Date, Date] {
  return [new Date(end.getTime() - Math.min(hours * HOUR_MS, maxDuration(retentionDays))), end];
}
