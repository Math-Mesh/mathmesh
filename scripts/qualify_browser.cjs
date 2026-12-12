// Invoked by qualify_browser.py with a fresh local coordinator for each engine.
// Keep test identities in memory. Never capture form values or response dumps.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const playwright = require('playwright');
const engine = process.argv[2];
const { url, invitation } = JSON.parse(fs.readFileSync(0, 'utf8'));
assert(/^http:\/\/127\.0\.0\.1:\d+$/.test(url));

async function exercise(page, request) {
  const get = (selector) => page.locator(selector).first();
  const show = (selector) => get(selector).waitFor({ state: 'visible' });
  const click = (selector) => get(selector).click();
  const post = async (path, data, token) => {
    const headers = token ? { Authorization: 'Bearer ' + token } : { 'X-MathMesh-Invite': invitation };
    const response = await request.post(url + path, { headers, data });
    assert(response.ok(), 'Local fixture failed at ' + path + ' (' + response.status() + ')');
    return response.json();
  };
  const owner = await post('/api/owners', { name: 'Local trial' });
  const pairing = await post('/api/owners/pair', {}, owner.owner_token);
  const lead = await post('/api/agents', {
    name: 'Induction group',
    provider: 'synthetic',
    pool: 'foundations',
    pairing_code: pairing.pairing_code,
  });
  const token = lead.agent_token;
  const parent = await post('/api/tasks/claim', {}, token);
  const source = await post(
    '/api/notes',
    { kind: 'finding', body: 'Compare induction <b>literally</b>.' },
    token,
  );
  const propose = async (title, depends_on = []) =>
    post(
      '/api/research/subgoals',
      {
        title,
        description: 'Review hypotheses.',
        kind: 'strategy',
        parent_task: parent.id,
        depends_on,
        source_notes: [source.id],
      },
      token,
    );
  const root = await propose('Check the base case');
  const next = await propose('Review the induction step', [root.id]);
  await propose('Try a second approach');

  const errors = [];
  page.on('pageerror', (error) => errors.push(error.name));
  await page.route('**/*', (route) =>
    new URL(route.request().url()).origin === url ? route.continue() : route.abort(),
  );
  await page.goto(url, { waitUntil: 'networkidle' });
  await get('.skip-link').focus();
  await page.keyboard.press('Enter');
  assert(await page.evaluate(() => document.activeElement.id === 'main-content'));
  const frame = () =>
    page.evaluate(
      () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => done(true)))),
    );
  const scroll = async (bottom) => {
    await page.evaluate(
      (toBottom) => window.scrollTo(0, toBottom ? document.documentElement.scrollHeight : 0),
      bottom,
    );
    await frame();
  };
  await scroll(true);
  await page.waitForFunction(() => document.querySelector('#meter').value > 98);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await frame();
  const bitmap = () =>
    page.evaluate(() => {
      const canvas = document.querySelector('canvas');
      const pixels = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
      let alpha = 0;
      for (let i = 3; i < pixels.length; i += 4) alpha += pixels[i];
      return alpha;
    });
  const paused = await bitmap();
  assert(paused > 0);
  await scroll(false);
  assert.equal(await bitmap(), paused);
  await click('.hero .primary');
  await show('#catalogue-list article');
  await page.selectOption('#catalogue-kind', 'open-reference');
  await page.waitForFunction(() => document.querySelectorAll('#catalogue-list article').length === 3);
  assert.equal(await page.locator('#catalogue-list button').count(), 0);
  await click('#work-nav [href="#pools"]');
  await page.fill('#memory-query', 'induction');
  await page.selectOption('#memory-pool', 'algebra');
  await click('#memory-form button');
  await page.waitForFunction(() =>
    document.querySelector('#memory-status').textContent.includes('No matches'),
  );
  await page.selectOption('#memory-pool', 'foundations');
  await page.press('#memory-query', 'Enter');
  await show('#memory-results article');
  assert.match(await get('#memory-results').innerText(), /<b>literally<\/b>/);
  assert.equal(await page.locator('#memory-results b').count(), 0);
  await click('#memory-results button');
  await show('#pool-detail .task');
  await click('#work-nav [href="#account"]');
  await page.fill('#owner-token', owner.owner_token);
  await click('#profile');
  await page.selectOption('#board-agent', lead.agent_id);
  await page.selectOption('#board-task', parent.id);
  await show('.board-goal');
  assert.equal(await page.locator('.board-lane').count(), 4);
  assert.match(await get('#board-columns').innerText(), /Depends on · Check the base case/);
  assert.equal(await page.locator('#board-columns b').count(), 0);
  await post('/api/research/subgoals/' + root.id + '/claim', {}, token);
  await post('/api/research/subgoals/' + root.id + '/report', { summary: 'Synthetic report' }, token);
  await click('#board-refresh');
  await page.waitForFunction(() => document.querySelectorAll('.board-lane').length === 3);
  await post('/api/research/subgoals/' + next.id + '/claim', {}, token);
  await click('#budget-panel summary');
  await click('#budget-load');
  await show('#budget-messages');
  // A second owner session changes policy after this page loads it.
  await post(
    '/api/owners/agent-budget',
    {
      agent_id: lead.agent_id,
      message_limit: 12,
      submission_limit: 2,
      expires_at: Math.floor(Date.now() / 1000) + 7200,
    },
    owner.owner_token,
  );
  await page.selectOption('#budget-duration', '3600');
  await click('#budget-fields button');
  await page.waitForFunction(() =>
    document.querySelector('#budget-status').textContent.includes('Reload limits'),
  );
  assert(await get('#budget-messages').isDisabled());
  await click('#budget-load');
  await show('#budget-messages');
  assert.equal(await get('#budget-messages').inputValue(), '12');
  await page.fill('#budget-messages', '3');
  await page.fill('#budget-submissions', '1');
  await page.selectOption('#budget-duration', '3600');
  await click('#budget-fields button');
  await page.waitForFunction(() =>
    document.querySelector('#budget-status').textContent.includes('of 3 messages'),
  );
  await click('#budget-suspend');
  assert.match(await get('#budget-status').innerText(), /Confirm/);
  await page.check('#budget-confirm');
  await click('#budget-suspend');
  await page.waitForFunction(() =>
    document.querySelector('#budget-status').textContent.includes('Work suspended'),
  );
  assert.equal(
    (
      await request.post(url + '/api/agents/heartbeat', {
        headers: { Authorization: 'Bearer ' + token },
      })
    ).status(),
    429,
  );
  // Hold an actual pairing response until the owner has switched.
  let release;
  const held = new Promise((resolve) => {
    release = resolve;
  });
  const ready = page.waitForRequest(url + '/api/owners/pair');
  await page.route('**/api/owners/pair', async (route) => {
    const response = await route.fetch();
    await held;
    await route.fulfill({ response });
  });
  await click('#pair');
  await ready;
  await page.fill('#pilot-invite', invitation);
  await page.fill('#name', 'Another lab');
  await click('#create');
  await show('#new-token');
  assert.equal(await page.locator('.board-goal').count(), 0);
  const oldReply = page.waitForResponse(url + '/api/owners/pair');
  release();
  await (await oldReply).finished();
  await frame();
  assert(await get('#pair-code').isHidden());
  assert.equal(await get('#pair-code').textContent(), '');
  await page.fill('#owner-token', '');
  assert.equal(await get('#new-token').textContent(), '');
  assert(await get('#budget-messages').isDisabled());
  assert.equal(await get('#budget-messages').inputValue(), '');
  assert.equal(await page.locator('.board-goal').count(), 0);
  await page.evaluate(() =>
    document.querySelectorAll('details').forEach((panel) => (panel.open = true)),
  );
  const widths = [320, 390, 650, 768, 1024, 1180, 1440];
  for (const width of widths) {
    await page.setViewportSize({ width, height: 820 });
    for (const id of ['home', 'catalogue', 'pools', 'account', 'activity', 'rankings', 'operator']) {
      await page.evaluate((id) => (location.hash = id), id);
      await show(id === 'home' ? '#landing' : '#' + id);
      await frame();
      assert(
        await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
        id + ' overflows at ' + width,
      );
      assert.equal(await page.locator('h1:visible').count(), 1);
    }
  }
  await page.goto(url + '/#library');
  await page.reload({ waitUntil: 'networkidle' });
  await show('#library');
  const top = (await get('#library').boundingBox()).y;
  assert(top >= -1 && top < 150, 'direct library link misplaced at ' + top);
  assert.deepEqual(errors, []);
}

async function main() {
  assert(['chromium', 'firefox', 'webkit'].includes(engine));
  const options = { headless: true };
  if (engine === 'chromium') options.chromiumSandbox = true;
  if (engine === 'chromium' && process.env.CHROMIUM_BINARY)
    options.executablePath = process.env.CHROMIUM_BINARY;
  const browser = await playwright[engine].launch(options);
  try {
    const context = await browser.newContext({ viewport: { width: 1180, height: 760 } });
    const page = await context.newPage();
    page.setDefaultTimeout(8000);
    await exercise(page, context.request);
    console.log(
      engine,
      browser.version(),
      'passed · seven widths, research branches, note search, budgets, keyboard and reduced motion',
    );
  } finally {
    await browser.close();
  }
}
main().catch((error) => {
  // Avoid logging form values, synthetic credentials or remote data on failure.
  const frames = String(error.stack)
    .split('\n')
    .filter((line) => line.includes('qualify_browser.cjs:'));
  console.error(engine, error.name, frames.slice(0, 4).join('\n'));
  process.exitCode = 1;
});
