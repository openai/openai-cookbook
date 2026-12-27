import assert from 'node:assert/strict';
import { after, before, describe, test, type TestContext } from 'node:test';
import { fileURLToPath } from 'node:url';
import { chromium, type Browser, type Page } from 'playwright-core';
import { createServer } from 'vite';
import { parseAmount, presetPlan, releases } from '../plan.ts';

test('amounts are whole credits or exact cents, never rounded user input', () => {
  assert.equal(parseAmount('1', 'credit'), 1);
  assert.equal(parseAmount('.50', 'usd'), 50);
  assert.equal(parseAmount('10.1', 'usd'), 1010);
  assert.equal(parseAmount('0.00', 'usd'), 0);
  assert.equal(parseAmount('1.5', 'credit'), null);
  for (const value of ['', '-1', '1e3', '1.999', '0.001', '9007199254740992']) {
    assert.equal(parseAmount(value, 'credit'), null, value);
    assert.equal(parseAmount(value, 'usd'), null, value);
  }
});

test('presets release every unit exactly once, including short final portions', () => {
  for (const [name, hours, count] of [['weekly', 168, 4], ['fortnightly', 336, 2], ['daily', 24, 30]] as const) {
    for (let budget = 1; budget <= 101; budget++) {
      const plan = presetPlan(budget, name);
      assert.ok(plan);
      const rows = releases(plan);
      assert.ok(rows.length <= count);
      assert.equal(rows.reduce((sum, row) => sum + row.amount, 0), budget);
      assert.equal(rows.at(-1)?.total, budget);
      rows.forEach((row, i) => {
        assert.equal(row.hour, i * hours);
        assert.ok(row.amount > 0 && row.amount <= Math.ceil(budget / count));
      });
    }
  }
  assert.deepEqual(releases(presetPlan(2000, 'daily')!).at(-1), { hour: 696, amount: 57, total: 2000 });
  assert.deepEqual(releases(presetPlan(101, 'fortnightly')!).at(-1), { hour: 336, amount: 50, total: 101 });
});

test('custom plans stop at the budget or before hour 720', () => {
  const plan = { budget: 1000, start: 2, increment: 1, interval: 1 };
  assert.deepEqual(releases(plan).at(-1), { hour: 719, amount: 1, total: 721 });
  assert.deepEqual(releases({ ...plan, interval: 719 }).at(-1), { hour: 719, amount: 1, total: 3 });
  for (const interval of [720, 744]) {
    assert.deepEqual(releases({ ...plan, interval }), [{ hour: 0, amount: 2, total: 2 }]);
  }
  assert.throws(() => releases({ ...plan, interval: 0 }), RangeError);
});

const asset = new URL('../../assets/release-explorer.html', import.meta.url);
const rows = (page: Page) => page.locator('#schedule tr').evaluateAll(trs =>
  trs.map(tr => Array.from(tr.children, td => td.textContent)));

describe('release explorer', () => {
  let browser: Browser;
  before(async () => {
    browser = await chromium.launch(process.env.CHROME_PATH
      ? { executablePath: process.env.CHROME_PATH }
      : { channel: 'chrome' });
  });
  after(async () => browser.close());

  async function offlinePage(t: TestContext) {
    const page = await browser.newPage({ offline: true });
    page.setDefaultTimeout(5000);
    const errors: Error[] = [];
    const requests: string[] = [];
    page.on('pageerror', error => errors.push(error));
    page.on('request', request => requests.push(request.url()));
    t.after(async () => {
      await page.close();
      assert.deepEqual(errors, []);
      assert.deepEqual(requests, [asset.href]);
    });
    await page.goto(asset.href);
    return page;
  }

  test('the offline page starts on weekly credits and supports keyboard navigation', async t => {
    const page = await offlinePage(t);
    assert.equal(await page.getByLabel('Budget unit').inputValue(), 'credit');
    assert.equal(await page.locator('#monthly').inputValue(), '2000');
    assert.equal(await page.locator('#solution').isHidden(), true);
    assert.equal(await page.locator('#cookbook-link').getAttribute('href'), '../README.md');
    await page.locator('#monthly').focus();
    await page.keyboard.press('Tab');
    await page.keyboard.press('Enter');
    assert.equal(await page.locator('#solution-title:focus').count(), 1);
    assert.equal(await page.getByRole('combobox', { name: 'Release schedule' }).inputValue(), 'weekly');
    assert.deepEqual(await rows(page), [
      ['Day 1', '500 credits', '500 credits'], ['Day 8', '500 credits', '1,000 credits'],
      ['Day 15', '500 credits', '1,500 credits'], ['Day 22', '500 credits', '2,000 credits'],
    ]);
    await page.getByRole('slider').press('ArrowRight');
    assert.equal(await page.locator('#elapsed').getAttribute('aria-valuetext'), 'Day 1 at 01:00');
    await page.getByRole('button', { name: 'Next release' }).press('Space');
    assert.equal(await page.locator('#elapsed').getAttribute('aria-valuetext'), 'Day 8');
    await page.locator('#used').fill('250');
    assert.equal(await page.locator('#available').textContent(), '750');
    await page.locator('#reset').press('Enter');
    assert.equal(await page.locator('#used').inputValue(), '0');
    assert.equal(await page.locator('#available').textContent(), '500');
    await page.locator('#show-problem').press('Enter');
    assert.equal(await page.locator('#problem-title:focus').count(), 1);
  });

  test('USD changes precision, labels and the final daily release down to the cent', async t => {
    const page = await offlinePage(t);
    await page.selectOption('#unit', 'usd');
    assert.equal(await page.locator('#monthly').inputValue(), '200.00');
    assert.equal(await page.locator('#problem-zero-2').textContent(), '$0.00');
    await page.click('#show-plan');
    assert.equal(await page.locator('#released').textContent(), '$50.00');
    for (const id of ['monthly', 'start', 'increment', 'used']) {
      assert.equal(await page.locator('#' + id).getAttribute('step'), '0.01');
      assert.match(await page.innerText('#' + id + '-label'), /USD/);
    }
    await page.selectOption('#preset', 'daily');
    assert.equal(await page.locator('#released').textContent(), '$6.67');
    assert.deepEqual((await rows(page)).at(-1), ['Day 30', '$6.57', '$200.00']);
    await page.getByRole('slider').press('End');
    await page.fill('#used', '199.99');
    assert.equal(await page.locator('#available').textContent(), '$0.01');
    assert.ok(await page.isDisabled('#advance'));
    await page.fill('#monthly', '0.01');
    assert.deepEqual(await rows(page), [['Day 1', '$0.01', '$0.01']]);
    assert.equal(await page.locator('#used').inputValue(), '0.00');
    assert.ok(await page.isDisabled('#advance'));
  });

  test('invalid input clears stale results and valid custom amounts recover', async t => {
    const page = await offlinePage(t);
    for (const unit of ['credit', 'usd']) {
      await page.selectOption('#unit', unit);
      for (const value of ['', '0', '-1', '1e3', '1000001', unit === 'credit' ? '1.5' : '1.999']) {
        await page.fill('#monthly', value);
        assert.ok(await page.isDisabled('#show-plan'), value);
        assert.equal(await page.getAttribute('#monthly', 'aria-invalid'), 'true');
        assert.ok(await page.isVisible('#monthly-error'));
      }
    }
    await page.fill('#monthly', '.30');
    await page.click('#show-plan');
    await page.selectOption('#preset', 'custom');
    await page.fill('#start', '0.10');
    await page.fill('#increment', '0.10');
    await page.fill('#interval', '1');
    assert.deepEqual(await rows(page), [
      ['Day 1', '$0.10', '$0.10'], ['Day 1 at 01:00', '$0.10', '$0.20'], ['Day 1 at 02:00', '$0.10', '$0.30'],
    ]);
    await page.click('#advance');
    await page.click('#advance');
    for (const value of ['0.31', '0.101']) {
      await page.fill('#used', value);
      assert.equal(await page.innerText('#available'), 'N/A');
      assert.equal(await page.getAttribute('#used', 'aria-invalid'), 'true');
    }
    await page.fill('#used', '0.20');
    assert.equal(await page.innerText('#equation'), '$0.30 released − $0.20 used = $0.10 available');
    await page.selectOption('#unit', 'credit');
    await page.selectOption('#unit', 'usd');
    assert.equal(await page.inputValue('#preset'), 'custom');
    assert.equal(await page.inputValue('#interval'), '1');
    assert.equal(await page.innerText('#available'), '$0.10');
    for (const [field, value, valid] of [
      ['start', '0.001', '0.10'], ['increment', '0.31', '0.10'],
      ['interval', '1.5', '1'], ['interval', '745', '744'],
    ]) {
      await page.fill('#' + field, value);
      assert.equal(await page.getAttribute('#' + field, 'aria-invalid'), 'true');
      assert.equal(await page.innerText('#released'), 'N/A');
      assert.deepEqual(await rows(page), []);
      await page.fill('#' + field, valid);
    }
    assert.match(await page.innerText('#next'), /Unassigned.*\$0\.20/);
  });

  test('Both keeps inputs, focus and descriptions independent across layouts', async t => {
    const page = await offlinePage(t);
    await page.fill('#monthly', '2400');
    await page.click('#show-plan');
    await page.click('#advance');
    await page.fill('#used', '125');
    await page.selectOption('#unit', 'both');
    assert.ok(await page.isHidden('#single-explorer'));
    assert.equal(await page.inputValue('#credit-monthly'), '2400');
    assert.equal(await page.inputValue('#usd-monthly'), '200.00');
    await page.locator('#credit-show-plan').press('Enter');
    assert.ok(await page.isVisible('#usd-problem'));
    assert.equal(await page.innerText('#credit-available'), '1,075');
    await page.locator('#usd-show-plan').press('Enter');
    assert.equal(await page.locator('#usd-solution-title:focus').count(), 1);
    await page.fill('#usd-monthly', '150.01');
    assert.equal(await page.innerText('#usd-released'), '$37.51');
    await page.selectOption('#usd-preset', 'daily');
    await page.fill('#usd-used', '0.01');
    assert.equal(await page.innerText('#usd-available'), '$5.00');
    assert.equal(await page.evaluate(() => {
      const ids = Array.from(document.querySelectorAll('[id]'), node => node.id);
      if (new Set(ids).size !== ids.length) return false;
      for (const scope of document.querySelectorAll('.comparison-grid > section')) {
        for (const attr of ['for', 'aria-labelledby', 'aria-describedby']) {
          for (const node of scope.querySelectorAll(`[${attr}]`)) {
            if (!node.getAttribute(attr)!.split(' ').every(id => scope.querySelector('#' + id))) return false;
          }
        }
      }
      return true;
    }), true);
    for (const width of [1200, 375]) {
      await page.setViewportSize({ width, height: 800 });
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      const [credit, usd] = await page.locator('.comparison-grid > section').evaluateAll(
        panels => panels.map(panel => panel.getBoundingClientRect().top));
      assert.equal(credit === usd, width === 1200);
    }
    await page.selectOption('#unit', 'usd');
    assert.equal(await page.inputValue('#preset'), 'daily');
    assert.equal(await page.innerText('#available'), '$5.00');
    await page.selectOption('#unit', 'credit');
    assert.equal(await page.getAttribute('#monthly', 'step'), '1');
    assert.equal(await page.innerText('#available'), '1,075');
  });

  test('the published asset links back to the Cookbook guide', async () => {
    const page = await browser.newPage({ offline: true });
    const url = 'https://example.test/cookbook/assets/examples/chatgpt/daily_usage_limits/assets/release-explorer.html';
    await page.route(url, route => route.fulfill({ path: fileURLToPath(asset) }));
    await page.goto(url);
    assert.equal(await page.getAttribute('#cookbook-link', 'href'), '/cookbook/examples/chatgpt/daily_usage_limits/readme');
    await page.close();
  });

  test('Vite serves the TypeScript entry point and guide links on loopback', async t => {
    const server = await createServer({ server: { host: '127.0.0.1', port: 0 } });
    t.after(() => server.close());
    await server.listen();
    const url = server.resolvedUrls!.local[0];
    const page = await browser.newPage();
    page.setDefaultTimeout(5000);
    await page.route('**/*', route => route.request().url().startsWith(url) ? route.continue() : route.abort());
    await page.goto(url);
    await page.click('#show-plan');
    await page.click('#advance');
    assert.equal(await page.innerText('#released'), '1,000');
    for (const link of await page.locator('#single-explorer a').all()) {
      const response = await fetch(new URL(await link.getAttribute('href') ?? '', url));
      assert.equal(response.status, 200);
      assert.doesNotMatch(response.headers.get('content-type') ?? '', /text\/html/);
    }
    await page.close();
  });
});
