type Plan = { interval: number; start: number; increment: number; budget: number };

function createExplorer(scope: HTMLElement, initialUnit = 'credit', prefix = '') {
  const MONTH_HOURS = 720;
  const MAX_BUDGET = 1000000;
  const element = <T extends HTMLElement = HTMLElement>(id: string) => scope.querySelector<T>(`#${prefix}${id}`);
  if (window.location.pathname.startsWith('/cookbook/assets/')) {
    element<HTMLAnchorElement>('cookbook-link').href = '/cookbook/examples/chatgpt/daily_usage_limits/readme';
  }
  const number = (value: number) => value.toLocaleString('en-US');
  const dollarFormatter = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
  let unit = initialUnit;
  const fields = ['monthly', 'preset', 'interval', 'start', 'increment', 'elapsed', 'used'];
  // Amounts are whole credits or integer cents throughout the calculation.
  function parseAmount(value: string, selectedUnit = unit) {
    if (selectedUnit === 'credit') return /^\d+$/.test(value) && Number.isSafeInteger(Number(value)) ? Number(value) : null;
    if (!/^(?:\d+(?:\.\d{0,2})?|\.\d{1,2})$/.test(value)) return null;
    const [whole, fraction = ''] = value.split('.');
    const cents = Number(whole || '0') * 100 + Number(fraction.padEnd(2, '0'));
    return Number.isSafeInteger(cents) ? cents : null;
  }
  const inputAmount = (value: number) => unit === 'usd' ? `${Math.floor(value / 100)}.${String(value % 100).padStart(2, '0')}` : String(value);
  const amount = (value: number) => unit === 'usd' ? dollarFormatter.format(value / 100) : number(value);
  const withUnit = (value: number) => unit === 'usd' ? amount(value) : `${number(value)} ${value === 1 ? 'credit' : 'credits'}`;
  const precision = () => unit === 'usd' ? 'US dollars with no more than two decimal places' : 'whole credits';
  const atHour = (hour: number) => `day ${Math.floor(hour / 24) + 1}${hour % 24 ? ` at ${String(hour % 24).padStart(2, '0')}:00` : ''}`;
  const validInteger = (id: string) => /^\d+$/.test(element<HTMLInputElement>(id).value) && element<HTMLInputElement>(id).checkValidity() && Number.isSafeInteger(Number(element<HTMLInputElement>(id).value));
  function readAmount(id: string) {
    const value = parseAmount(element<HTMLInputElement>(id).value);
    const min = parseAmount(element<HTMLInputElement>(id).min);
    const max = parseAmount(element<HTMLInputElement>(id).max);
    return value !== null && value >= min && value <= max ? value : null;
  }
  function readBudget() { return readAmount('monthly'); }
  function presetPlan(budget: number) {
    const settings = { weekly: [168, 4], fortnightly: [336, 2], daily: [24, 30] }[element<HTMLSelectElement>('preset').value];
    if (!settings) return null;
    const [interval, portions] = settings;
    const release = Math.ceil(budget / portions);
    return { interval, start: release, increment: release, budget };
  }
  function readPlan(budget = readBudget()) {
    if (budget === null) return null;
    if (element<HTMLSelectElement>('preset').value !== 'custom') return presetPlan(budget);
    const start = readAmount('start'), increment = readAmount('increment');
    if (!validInteger('interval') || start === null || increment === null) return null;
    return { interval: Number(element<HTMLInputElement>('interval').value), start, increment, budget };
  }
  function releases(plan: Plan) {
    const rows = [];
    let previous = 0;
    for (let hour = 0; hour < MONTH_HOURS; hour += plan.interval) {
      const total = Math.min(plan.budget, plan.start + Math.floor(hour / plan.interval) * plan.increment);
      if (total > previous) rows.push({ hour, amount: total - previous, total });
      previous = total;
      if (total === plan.budget) break;
    }
    return rows;
  }
  function updateUnitLabels() {
    const usd = unit === 'usd';
    const suffix = usd ? 'US dollars (USD)' : 'credits';
    element('monthly-label').textContent = `Example monthly budget per person (${suffix})`;
    element('monthly-hint').textContent = usd ? 'Start with this $200.00 example, or enter a budget your organization would use.' : 'Start with this 2,000-credit example, or enter a budget your organization would use.';
    element('start-label').textContent = `Initial release in ${suffix}`;
    element('increment-label').textContent = `Amount per later release (${suffix})`;
    element('used-label').textContent = `Used so far this month (${suffix})`;
    element('available-label').textContent = usd ? 'USD after usage' : 'credits after usage';
    element('problem-used-label').textContent = usd ? 'USD used' : 'credits used';
    for (const id of ['monthly', 'start', 'increment', 'used']) {
      element<HTMLInputElement>(id).step = usd ? '0.01' : '1';
      element<HTMLInputElement>(id).min = id === 'used' ? '0' : usd ? '0.01' : '1';
      element(id).inputMode = usd ? 'decimal' : 'numeric';
    }
    element<HTMLInputElement>('monthly').max = String(MAX_BUDGET);
    for (const week of [2, 3, 4]) element(`problem-zero-${week}`).textContent = amount(0);
  }
  function showFrame(solution: boolean) {
    element('problem').hidden = solution;
    element('solution').hidden = !solution;
    element(solution ? 'solution-title' : 'problem-title').focus();
  }
  function render() {
    const budget = readBudget();
    const validBudget = budget !== null;
    element('monthly-error').hidden = validBudget;
    element('monthly-error').textContent = validBudget ? '' : `Enter a monthly budget from ${withUnit(1)} to ${withUnit(MAX_BUDGET * (unit === 'usd' ? 100 : 1))}, in ${precision()}.`;
    element('monthly').setAttribute('aria-invalid', String(!validBudget));
    element<HTMLButtonElement>('show-plan').disabled = !validBudget;
    element('problem-budget').textContent = validBudget ? withUnit(budget) : 'N/A';
    element('problem-used').textContent = validBudget ? amount(budget) : 'N/A';
    element('problem-used').classList.toggle('long-amount', validBudget && amount(budget).length > 10);
    element('budget-total').textContent = validBudget ? `of ${withUnit(budget)}${unit === 'usd' ? ' USD' : ''}` : 'Monthly budget needed';
    element('schedule-caption').textContent = validBudget ? `One person's illustrative monthly budget: ${withUnit(budget)}${unit === 'usd' ? ' USD' : ''}` : 'Choose a monthly budget to see its releases';
    if (validBudget) {
      for (const id of ['start', 'increment']) element<HTMLInputElement>(id).max = inputAmount(budget);
      const preset = presetPlan(budget);
      if (preset) for (const id of ['interval', 'start', 'increment']) element<HTMLInputElement>(id).value = id === 'interval' ? String(preset[id]) : inputAmount(preset[id]);
    }
    const plan = readPlan(budget);
    const elapsed = Number(element<HTMLInputElement>('elapsed').value);
    element('day').textContent = atHour(elapsed).replace('day', 'Day');
    element('elapsed').setAttribute('aria-valuetext', element('day').textContent);
    for (const id of ['interval', 'start', 'increment']) {
      const valid = element<HTMLSelectElement>('preset').value !== 'custom' || (id === 'interval' ? validInteger(id) : readAmount(id) !== null);
      element(id).setAttribute('aria-invalid', String(!valid));
    }
    if (!plan) {
      element('released').textContent = 'N/A'; element('available').textContent = 'N/A';
      element('equation').textContent = validBudget ? `Enter release amounts in ${precision()}, from ${withUnit(1)} to ${withUnit(budget)}, and a whole-hour interval from 1 to 744.` : 'Choose a valid monthly budget above.';
      element('equation').classList.add('error'); element('next').textContent = '';
      element('plan-summary').textContent = '';
      element('schedule').replaceChildren(); element<HTMLButtonElement>('advance').disabled = true;
      element('used-bar').style.width = '0%'; element('available-bar').style.width = '0%';
      return;
    }
    const rows = releases(plan);
    const released = Math.min(budget, plan.start + Math.floor(elapsed / plan.interval) * plan.increment);
    const nextRelease = rows.find(row => row.hour > elapsed);
    element('released').textContent = amount(released);
    element<HTMLInputElement>('used').max = inputAmount(released);
    element<HTMLButtonElement>('advance').disabled = !nextRelease;
    element('next').textContent = nextRelease ? `Next release: ${withUnit(nextRelease.amount)} on ${atHour(nextRelease.hour)}.` : released === budget ? `The monthly budget of ${withUnit(budget)} has now been released.` : `Unassigned by this month's release plan: ${withUnit(budget - released)}.`;
    const cadence = { 1: 'hour', 24: 'day', 168: 'week', 336: 'two weeks' }[plan.interval] ?? `${plan.interval} hours`;
    const last = rows[rows.length - 1];
    element('plan-summary').textContent = `${withUnit(plan.start)} on day 1, then ${withUnit(plan.increment)} every ${cadence}, up to ${withUnit(budget)} for the month.` + (rows.length > 1 && last.amount < plan.increment ? ` The final release is ${withUnit(last.amount)}.` : '');
    const used = readAmount('used');
    if (used === null) {
      element('available').textContent = 'N/A'; element('equation').textContent = `Enter usage from ${withUnit(0)} to ${withUnit(released)}, in ${precision()}.`;
      element('equation').classList.add('error'); element('used').setAttribute('aria-invalid', 'true');
      element('used-bar').style.width = '0%'; element('available-bar').style.width = '0%';
    } else {
      const available = released - used;
      element('available').textContent = amount(available);
      element('equation').textContent = `${withUnit(released)} released − ${withUnit(used)} used = ${withUnit(available)} available`;
      element('equation').classList.remove('error'); element('used').setAttribute('aria-invalid', 'false');
      element('used-bar').style.width = `${used / budget * 100}%`;
      element('available-bar').style.width = `${available / budget * 100}%`;
    }
    element('schedule').replaceChildren(...rows.map(row => {
      const tr = document.createElement('tr');
      for (const text of [atHour(row.hour).replace('day', 'Day'), withUnit(row.amount), withUnit(row.total)]) {
        const td = document.createElement('td'); td.textContent = text; tr.append(td);
      }
      return tr;
    }));
  }
  element('show-plan').addEventListener('click', () => showFrame(true));
  element('show-problem').addEventListener('click', () => showFrame(false));
  element('preset').addEventListener('change', () => {
    element('custom-controls').hidden = element<HTMLSelectElement>('preset').value !== 'custom';
    element<HTMLInputElement>('elapsed').value = '0'; element<HTMLInputElement>('used').value = inputAmount(0); render();
  });
  element('monthly').addEventListener('input', () => {
    element<HTMLInputElement>('elapsed').value = '0'; element<HTMLInputElement>('used').value = inputAmount(0); render();
  });
  ['interval', 'start', 'increment', 'elapsed', 'used'].forEach(id => element(id).addEventListener('input', render));
  element('advance').addEventListener('click', () => {
    const plan = readPlan(); if (!plan) return;
    const next = releases(plan).find(row => row.hour > Number(element<HTMLInputElement>('elapsed').value));
    if (next) element<HTMLInputElement>('elapsed').value = String(next.hour);
    render();
  });
  element('reset').addEventListener('click', () => { element<HTMLInputElement>('elapsed').value = '0'; element<HTMLInputElement>('used').value = inputAmount(0); render(); });
  return {
    save: () => Object.fromEntries(fields.map(id => [id, element<HTMLInputElement>(id).value])),
    load: (nextUnit: string, values: Record<string, string>) => {
      unit = nextUnit;
      updateUnitLabels();
      for (const id of fields) element<HTMLInputElement>(id).value = values[id];
      element('custom-controls').hidden = element<HTMLSelectElement>('preset').value !== 'custom';
      render();
    }
  };
}
const savedInputs = {
  credit: { monthly: '2000', preset: 'weekly', interval: '168', start: '500', increment: '500', elapsed: '0', used: '0' },
  usd: { monthly: '200.00', preset: 'weekly', interval: '168', start: '50.00', increment: '50.00', elapsed: '0', used: '0.00' }
};
const singleScope = document.getElementById('single-explorer');
// Clone the original markup before rendering. Unique IDs keep labels and
// assistive-technology relationships local to each independent example.
function comparisonScope(unit: string) {
  const scope = document.getElementById(`${unit}-explorer`);
  const template = singleScope.cloneNode(true) as HTMLElement;
  const prefix = `${unit}-`;
  template.removeAttribute('id');
  for (const node of template.querySelectorAll('[id]')) node.id = prefix + node.id;
  for (const name of ['for', 'aria-labelledby', 'aria-describedby']) {
    for (const node of template.querySelectorAll(`[${name}]`)) {
      node.setAttribute(name, node.getAttribute(name).split(' ').map(id => prefix + id).join(' '));
    }
  }
  scope.append(template);
  return createExplorer(scope, unit, prefix);
}
const comparisons = { credit: comparisonScope('credit'), usd: comparisonScope('usd') };
const single = createExplorer(singleScope);
let mode = 'credit';
single.load(mode, savedInputs[mode]);
const selector = document.getElementById('unit') as HTMLSelectElement;
selector.addEventListener('change', () => {
  if (mode === 'both') for (const unit of ['credit', 'usd']) savedInputs[unit] = comparisons[unit].save();
  else savedInputs[mode] = single.save();
  mode = selector.value;
  singleScope.hidden = mode === 'both';
  document.getElementById('comparison').hidden = mode !== 'both';
  if (mode === 'both') for (const unit of ['credit', 'usd']) comparisons[unit].load(unit, savedInputs[unit]);
  else single.load(mode, savedInputs[mode]);
});
