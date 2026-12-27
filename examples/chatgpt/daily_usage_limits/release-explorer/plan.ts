export type Unit = 'credit' | 'usd';

export interface Plan {
  budget: number;
  interval: number;
  start: number;
  increment: number;
}

const presets = new Map<string, [interval: number, portions: number]>([
  ['weekly', [168, 4]],
  ['fortnightly', [336, 2]],
  ['daily', [24, 30]],
]);

// Keep all arithmetic in whole credits or integer cents.
export function parseAmount(value: string, unit: Unit): number | null {
  if (unit === 'credit') {
    return /^\d+$/.test(value) && Number.isSafeInteger(Number(value)) ? Number(value) : null;
  }
  if (!/^(?:\d+(?:\.\d{0,2})?|\.\d{1,2})$/.test(value)) return null;
  const [whole, fraction = ''] = value.split('.');
  const cents = Number(whole) * 100 + Number(fraction.padEnd(2, '0'));
  return Number.isSafeInteger(cents) ? cents : null;
}

export function presetPlan(budget: number, preset: string): Plan | null {
  const settings = presets.get(preset);
  if (!settings) return null;
  const [interval, portions] = settings;
  const release = Math.ceil(budget / portions);
  return { budget, interval, start: release, increment: release };
}

export function releases({ budget, interval, start, increment }: Plan) {
  if (!Number.isSafeInteger(interval) || interval < 1) throw new RangeError('Expected a positive whole-hour interval');
  const rows = [];
  let total = 0;
  for (let hour = 0; hour < 30 * 24 && total < budget; hour += interval) {
    const amount = Math.min(budget - total, hour === 0 ? start : increment);
    total += amount;
    rows.push({ hour, amount, total });
  }
  return rows;
}
