import { parseAmount, presetPlan, releases, type Plan, type Unit } from './plan.ts';

const maxBudget = 1_000_000;
const dollars = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
const cadence: Record<number, string> = { 1: 'hour', 24: 'day', 168: 'week', 336: 'two weeks' };
const units = ['credit', 'usd'] as const;
const savedInputs = {
  credit: { monthly: '2000', preset: 'weekly', interval: '168', start: '500', increment: '500', elapsed: '0', used: '0' },
  usd: { monthly: '200.00', preset: 'weekly', interval: '168', start: '50.00', increment: '50.00', elapsed: '0', used: '0.00' },
};
type Inputs = typeof savedInputs.credit;

function atHour(hour: number) {
  const time = hour % 24 ? ` at ${String(hour % 24).padStart(2, '0')}:00` : '';
  return `day ${Math.floor(hour / 24) + 1}${time}`;
}

function required<T extends HTMLElement>(scope: ParentNode, id: string, type: new () => T): T {
  const node = scope.querySelector(`#${id}`);
  if (!(node instanceof type)) throw new Error(`Expected ${type.name} #${id}`);
  return node;
}

function createExplorer(scope: HTMLElement, prefix = '') {
  const element = (id: string) => required(scope, prefix + id, HTMLElement);
  const input = (id: string) => required(scope, prefix + id, HTMLInputElement);
  const monthly = input('monthly');
  const preset = required(scope, prefix + 'preset', HTMLSelectElement);
  const interval = input('interval');
  const start = input('start');
  const increment = input('increment');
  const elapsed = input('elapsed');
  const usage = input('used');
  const advance = required(scope, prefix + 'advance', HTMLButtonElement);
  const showPlan = required(scope, prefix + 'show-plan', HTMLButtonElement);
  let unit: Unit;
  let nextHour: number | undefined;

  if (window.location.pathname.startsWith('/cookbook/assets/')) {
    element('cookbook-link').setAttribute('href', '/cookbook/examples/chatgpt/daily_usage_limits/readme');
  }

  const inputAmount = (value: number) => unit === 'usd' ? (value / 100).toFixed(2) : String(value);
  const amount = (value: number) => unit === 'usd' ? dollars.format(value / 100) : value.toLocaleString('en-US');
  const withUnit = (value: number) => unit === 'usd' ? amount(value) : `${amount(value)} ${value === 1 ? 'credit' : 'credits'}`;
  const precision = () => unit === 'usd' ? 'US dollars with no more than two decimal places' : 'whole credits';

  function readAmount(field: HTMLInputElement) {
    const value = parseAmount(field.value, unit);
    const min = parseAmount(field.min, unit);
    const max = parseAmount(field.max, unit);
    return value !== null && min !== null && max !== null && value >= min && value <= max ? value : null;
  }

  function updatePlan(budget: number | null): Plan | null {
    const custom = preset.value === 'custom';
    element('custom-controls').hidden = !custom;
    if (budget !== null) start.max = increment.max = inputAmount(budget);
    if (!custom) {
      for (const field of [interval, start, increment]) field.setAttribute('aria-invalid', 'false');
      const plan = budget === null ? null : presetPlan(budget, preset.value);
      // Switching to Custom starts from the current preset.
      if (plan) {
        interval.value = String(plan.interval);
        start.value = inputAmount(plan.start);
        increment.value = inputAmount(plan.increment);
      }
      return plan;
    }
    const initial = readAmount(start);
    const later = readAmount(increment);
    const validInterval = /^\d+$/.test(interval.value) && interval.checkValidity();
    interval.setAttribute('aria-invalid', String(!validInterval));
    start.setAttribute('aria-invalid', String(initial === null));
    increment.setAttribute('aria-invalid', String(later === null));
    if (budget === null || !validInterval || initial === null || later === null) return null;
    return { budget, interval: interval.valueAsNumber, start: initial, increment: later };
  }

  function updateUnitLabels() {
    const usd = unit === 'usd';
    const suffix = usd ? 'US dollars (USD)' : 'credits';
    element('monthly-label').textContent = `Example monthly budget per person (${suffix})`;
    element('monthly-hint').textContent = usd
      ? 'Start with this $200.00 example, or enter a budget your organization would use.'
      : 'Start with this 2,000-credit example, or enter a budget your organization would use.';
    element('start-label').textContent = `Initial release in ${suffix}`;
    element('increment-label').textContent = `Amount per later release (${suffix})`;
    element('used-label').textContent = `Used so far this month (${suffix})`;
    element('available-label').textContent = usd ? 'USD after usage' : 'credits after usage';
    element('problem-used-label').textContent = usd ? 'USD used' : 'credits used';
    for (const field of [monthly, start, increment, usage]) {
      field.step = usd ? '0.01' : '1';
      field.min = field === usage ? '0' : field.step;
      field.inputMode = usd ? 'decimal' : 'numeric';
    }
    monthly.max = String(maxBudget);
    for (const week of [2, 3, 4]) element(`problem-zero-${week}`).textContent = amount(0);
  }

  function renderBudget(budget: number | null) {
    const valid = budget !== null;
    const total = valid ? withUnit(budget) + (unit === 'usd' ? ' USD' : '') : '';
    element('monthly-error').hidden = valid;
    element('monthly-error').textContent = valid ? '' :
      `Enter a monthly budget from ${withUnit(1)} to ${withUnit(maxBudget * (unit === 'usd' ? 100 : 1))}, in ${precision()}.`;
    monthly.setAttribute('aria-invalid', String(!valid));
    showPlan.disabled = !valid;
    element('problem-budget').textContent = valid ? withUnit(budget) : 'N/A';
    element('problem-used').textContent = valid ? amount(budget) : 'N/A';
    element('problem-used').classList.toggle('long-amount', valid && amount(budget).length > 10);
    element('budget-total').textContent = valid ? `of ${total}` : 'Monthly budget needed';
    element('schedule-caption').textContent = valid
      ? `One person's illustrative monthly budget: ${total}` : 'Choose a monthly budget to see its releases';
  }

  function render() {
    const budget = readAmount(monthly);
    renderBudget(budget);
    const plan = updatePlan(budget);
    const hour = elapsed.valueAsNumber;
    const day = atHour(hour).replace('day', 'Day');
    element('day').textContent = day;
    elapsed.setAttribute('aria-valuetext', day);

    const rows = plan ? releases(plan) : [];
    const next = rows.find(row => row.hour > hour);
    nextHour = next?.hour;
    advance.disabled = !next;
    element('schedule').replaceChildren(...rows.map(row => {
      const tr = document.createElement('tr');
      for (const text of [atHour(row.hour).replace('day', 'Day'), withUnit(row.amount), withUnit(row.total)]) {
        const td = document.createElement('td');
        td.textContent = text;
        tr.append(td);
      }
      return tr;
    }));

    const equation = element('equation');
    if (!plan || budget === null) {
      element('released').textContent = 'N/A';
      element('available').textContent = 'N/A';
      equation.textContent = budget !== null
        ? `Enter release amounts in ${precision()}, from ${withUnit(1)} to ${withUnit(budget)}, and a whole-hour interval from 1 to 744.`
        : 'Choose a valid monthly budget above.';
      equation.classList.add('error');
      element('next').textContent = '';
      element('plan-summary').textContent = '';
      element('used-bar').style.width = '0%';
      element('available-bar').style.width = '0%';
      return;
    }

    const released = rows.findLast(row => row.hour <= hour)?.total ?? 0;
    element('released').textContent = amount(released);
    usage.max = inputAmount(released);
    element('next').textContent = next
      ? `Next release: ${withUnit(next.amount)} on ${atHour(next.hour)}.`
      : released === budget ? `The monthly budget of ${withUnit(budget)} has now been released.`
      : `Unassigned by this month's release plan: ${withUnit(budget - released)}.`;
    const every = cadence[plan.interval] ?? `${plan.interval} hours`;
    const last = rows[rows.length - 1];
    element('plan-summary').textContent =
      `${withUnit(plan.start)} on day 1, then ${withUnit(plan.increment)} every ${every}, up to ${withUnit(budget)} for the month.` +
      (rows.length > 1 && last.amount < plan.increment ? ` The final release is ${withUnit(last.amount)}.` : '');

    const used = readAmount(usage);
    equation.classList.toggle('error', used === null);
    usage.setAttribute('aria-invalid', String(used === null));
    if (used === null) {
      element('available').textContent = 'N/A';
      equation.textContent = `Enter usage from ${withUnit(0)} to ${withUnit(released)}, in ${precision()}.`;
      element('used-bar').style.width = '0%';
      element('available-bar').style.width = '0%';
    } else {
      const available = released - used;
      element('available').textContent = amount(available);
      equation.textContent = `${withUnit(released)} released − ${withUnit(used)} used = ${withUnit(available)} available`;
      element('used-bar').style.width = `${used / budget * 100}%`;
      element('available-bar').style.width = `${available / budget * 100}%`;
    }
  }

  function showFrame(solution: boolean) {
    element('problem').hidden = solution;
    element('solution').hidden = !solution;
    element(solution ? 'solution-title' : 'problem-title').focus();
  }

  function reset() {
    elapsed.value = '0';
    usage.value = inputAmount(0);
    render();
  }

  showPlan.addEventListener('click', () => showFrame(true));
  element('show-problem').addEventListener('click', () => showFrame(false));
  preset.addEventListener('change', reset);
  monthly.addEventListener('input', reset);
  for (const field of [interval, start, increment, elapsed, usage]) field.addEventListener('input', render);
  advance.addEventListener('click', () => {
    if (nextHour !== undefined) elapsed.value = String(nextHour);
    render();
  });
  element('reset').addEventListener('click', reset);

  return {
    save(): Inputs {
      return {
        monthly: monthly.value, preset: preset.value, interval: interval.value, start: start.value,
        increment: increment.value, elapsed: elapsed.value, used: usage.value,
      };
    },
    load(nextUnit: Unit, values: Inputs) {
      unit = nextUnit;
      updateUnitLabels();
      preset.value = values.preset;
      monthly.value = values.monthly;
      interval.value = values.interval;
      start.value = values.start;
      increment.value = values.increment;
      elapsed.value = values.elapsed;
      usage.value = values.used;
      render();
    },
  };
}

const singleScope = required(document, 'single-explorer', HTMLDivElement);
const comparison = required(document, 'comparison', HTMLElement);
const selector = required(document, 'unit', HTMLSelectElement);

// Clone before rendering. Each label and accessible description belongs to one plan.
function comparisonScope(unit: Unit) {
  const scope = required(document, `${unit}-explorer`, HTMLElement);
  const template = singleScope.cloneNode(true) as HTMLDivElement;
  const prefix = `${unit}-`;
  template.removeAttribute('id');
  for (const node of template.querySelectorAll('[id]')) node.id = prefix + node.id;
  for (const name of ['for', 'aria-labelledby', 'aria-describedby']) {
    for (const node of template.querySelectorAll(`[${name}]`)) {
      const ids = node.getAttribute(name)!.split(' ');
      node.setAttribute(name, ids.map(id => prefix + id).join(' '));
    }
  }
  scope.append(template);
  return createExplorer(scope, prefix);
}

const comparisons = { credit: comparisonScope('credit'), usd: comparisonScope('usd') };
const single = createExplorer(singleScope);
let mode: Unit | 'both' = 'credit';
single.load(mode, savedInputs[mode]);
selector.addEventListener('change', () => {
  const selected = selector.value;
  if (selected !== 'credit' && selected !== 'usd' && selected !== 'both') return;
  if (mode === 'both') {
    for (const unit of units) savedInputs[unit] = comparisons[unit].save();
  } else {
    savedInputs[mode] = single.save();
  }
  mode = selected;
  singleScope.hidden = mode === 'both';
  comparison.hidden = mode !== 'both';
  if (mode === 'both') {
    for (const unit of units) comparisons[unit].load(unit, savedInputs[unit]);
  } else {
    single.load(mode, savedInputs[mode]);
  }
});
