const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const controllerSource = fs.readFileSync('web/public-refresh.js', 'utf8');
const source = fs.readFileSync('web/home-freshness.js', 'utf8');
const start = 1795430487000;
const minute = 60_000;
const base = {schemaVersion: 1, evaluatedAt: start / 1000, status: 'normal', causes: []};
const flush = async () => { for (let i = 0; i < 5; i++) await Promise.resolve(); await new Promise(resolve => setImmediate(resolve)); };

function response(report, {status = 200, etag = null, bodyHang = false} = {}) {
  return {status, ok: status >= 200 && status < 300,
    headers: {get: name => name.toLowerCase() === 'etag' ? etag : null},
    text: async () => bodyHang ? new Promise(() => {}) : JSON.stringify(report),
    json: async () => bodyHang ? new Promise(() => {}) : report};
}

async function render(report, {fail = false, hang = false, missing = false, withoutController = false, at = start} = {}) {
  let clock = at, visible = true, next = 0;
  const notice = {hidden: false};
  const message = {textContent: 'initial'};
  const searchFocus = {name: 'movie search', focus: () => { throw new Error('Health checks must not change focus'); }};
  const timers = new Map(), documentListeners = new Map(), windowListeners = new Map();
  const requests = [], replies = [];
  const fallback = fail ? {error: 'offline'} : hang ? {hang: true} : {report};
  const listen = (map, name, callback) => { if (!map.has(name)) map.set(name, new Set()); map.get(name).add(callback); };
  const unlisten = (map, name, callback) => map.get(name)?.delete(callback);
  const schedule = (fn, delay, repeat = false) => {
    const id = ++next; timers.set(id, {fn, delay, at: clock + delay, repeat}); return id;
  };
  class ClockDate extends Date {
    constructor(...args) { super(...(args.length ? args : [clock])); }
    static now() { return clock; }
  }
  const document = {
    activeElement: searchFocus,
    get visibilityState() { return visible ? 'visible' : 'hidden'; },
    get hidden() { return !visible; },
    getElementById: id => missing ? null : ({'home-freshness': notice, 'home-freshness-message': message})[id],
    addEventListener: (name, callback) => listen(documentListeners, name, callback),
    removeEventListener: (name, callback) => unlisten(documentListeners, name, callback),
  };
  const context = {
    document, Date: ClockDate, AbortController, console, performance: {now: () => clock - start},
    navigator: {onLine: true},
    fetch: async (url, options) => {
      requests.push({url, options});
      const reply = replies.length ? replies.shift() : fallback;
      if (reply.error) throw new Error(reply.error);
      if (reply.hang) return new Promise((resolve, reject) => options.signal.addEventListener('abort', () => reject(new Error('timeout'))));
      return response(reply.report, reply);
    },
    setTimeout: (fn, delay) => schedule(fn, delay), clearTimeout: id => timers.delete(id),
    setInterval: (fn, delay) => schedule(fn, delay, true), clearInterval: id => timers.delete(id),
    addEventListener: (name, callback) => listen(windowListeners, name, callback),
    removeEventListener: (name, callback) => unlisten(windowListeners, name, callback),
    scrollTo: () => { throw new Error('Health checks must not scroll'); },
  };
  context.window = context;
  vm.createContext(context);
  if (!withoutController) vm.runInContext(controllerSource, context);
  vm.runInContext(source, context);
  await flush();
  async function advance(ms) {
    const target = clock + ms;
    for (let iterations = 0; iterations < 2000; iterations++) {
      const due = [...timers.entries()].filter(([, timer]) => timer.at <= target).sort((a, b) => a[1].at - b[1].at)[0];
      if (!due) { clock = target; await flush(); return; }
      const [id, timer] = due; clock = timer.at;
      if (timer.repeat) timer.at += timer.delay;
      else timers.delete(id);
      timer.fn(); await flush();
    }
    throw new Error('Fake clock exceeded its timer allowance');
  }
  async function event(name, onDocument = false) {
    for (const callback of [...((onDocument ? documentListeners : windowListeners).get(name) || [])]) callback();
    await flush();
  }
  return {notice, message, requests, timers, document, searchFocus, advance,
    get now() { return clock; },
    reply: value => replies.push(value),
    setVisible: async value => { visible = value; await event('visibilitychange', true); },
    online: () => event('online'),
  };
}

test('current critical new-release delay is visible and links to the local report', async () => {
  const result = await render({...base, status: 'critical', causes: [{code: 'new_feed_stale', severity: 'critical'}]});
  assert.equal(result.notice.hidden, false);
  assert.match(result.message.textContent, /New-release updates are delayed/);
  assert.equal(result.requests.length, 1);
  assert.equal(result.requests[0].url, '/data/catalogue-health.json');
  assert.equal(result.requests[0].options.cache, 'no-cache');
  const html = fs.readFileSync('index.html', 'utf8');
  assert.match(html, /id="home-freshness"[^>]*>[^]*?<a href="\/data-status\/">Check catalogue update status<\/a>[^]*?<\/div>/);
});

test('a stalled fetch or response body times out without an unbounded in-flight check', async () => {
  for (const mode of ['fetch', 'body']) {
    const result = mode === 'fetch' ? await render(base, {hang: true}) : await render(base);
    if (mode === 'body') {
      result.reply({report: base, bodyHang: true});
      await result.advance(30 * minute);
    }
    await result.advance(5000);
    assert.equal(result.notice.hidden, false);
    assert.match(result.message.textContent, /can’t confirm/);
    result.reply({report: {...base, evaluatedAt: (result.now + 6 * minute) / 1000}});
    await result.advance(6 * minute);
    assert.equal(result.notice.hidden, true, 'a valid retry must recover after the deadline');
  }
});

test('release-delay causes remain distinct from other catalogue warnings', async () => {
  for (const code of ['release_check_missed', 'recent_scan_expired_window']) {
    const result = await render({...base, status: 'warning', causes: [{code, severity: 'warning'}]});
    assert.equal(result.notice.hidden, false);
    assert.match(result.message.textContent, /New-release updates are delayed/);
  }
  const other = await render({...base, status: 'warning', causes: [{code: 'request_budget_low', severity: 'warning'}]});
  assert.match(other.message.textContent, /checks need attention/);
  assert.doesNotMatch(other.message.textContent, /updates are delayed/);
});

test('a page automatically clears a recovered warning and later displays a new delay', async () => {
  const result = await render({...base, status: 'warning', causes: [{code: 'new_feed_stale', severity: 'warning'}]});
  result.reply({report: {...base, evaluatedAt: (start + 30 * minute) / 1000}});
  await result.advance(30 * minute);
  assert.equal(result.notice.hidden, true);
  result.reply({report: {...base, evaluatedAt: (start + 60 * minute) / 1000, status: 'critical', causes: [{code: 'release_check_missed', severity: 'critical'}]}});
  await result.advance(30 * minute);
  assert.equal(result.notice.hidden, false);
  assert.match(result.message.textContent, /updates are delayed/);
  assert.equal(result.requests.length, 3);
  assert.equal(result.document.activeElement, result.searchFocus);
  assert.ok(result.requests.every(request => request.url === '/data/catalogue-health.json'));
});

test('hidden pages defer requests and a visible return coalesces with other due events', async () => {
  const result = await render(base);
  await result.setVisible(false);
  await result.advance(31 * minute);
  assert.equal(result.requests.length, 1);
  result.reply({hang: true});
  await result.setVisible(true);
  await result.online();
  await result.setVisible(true);
  assert.equal(result.requests.length, 2, 'only one overdue request may be in flight');
  await result.advance(5000);
  assert.match(result.message.textContent, /can’t confirm/);
});

test('expired retained evidence becomes unknown without resetting its source time', async () => {
  const result = await render(base);
  assert.equal(result.notice.hidden, true);
  await result.setVisible(false);
  await result.advance(8 * 60 * minute + minute);
  assert.equal(result.notice.hidden, false);
  assert.match(result.message.textContent, /can’t confirm/);
  assert.equal(result.requests.length, 1);
});

test('a newer healthy report is not overwritten by an earlier report expiry', async () => {
  const old = {...base, evaluatedAt: (start - 8 * 60 * minute + 31 * minute) / 1000};
  const result = await render(old);
  assert.equal(result.notice.hidden, true);
  result.reply({report: {...base, evaluatedAt: (start + 30 * minute) / 1000}});
  await result.advance(30 * minute);
  assert.equal(result.notice.hidden, true);
  await result.advance(minute + 1);
  assert.equal(result.notice.hidden, true);
});

test('an older report cannot replace accepted evidence; a later valid report recovers', async () => {
  const result = await render(base);
  result.reply({report: {...base, evaluatedAt: base.evaluatedAt - 1}});
  await result.advance(30 * minute);
  assert.equal(result.notice.hidden, false);
  assert.match(result.message.textContent, /can’t confirm/);
  result.reply({report: {...base, evaluatedAt: (result.now + 6 * minute) / 1000}});
  await result.advance(6 * minute);
  assert.equal(result.notice.hidden, true);
});

test('conditional revalidation preserves the report timestamp and still expires it', async () => {
  const result = await render(base);
  result.reply({status: 304});
  await result.advance(30 * minute);
  assert.equal(result.notice.hidden, true);
  await result.setVisible(false);
  await result.advance(8 * 60 * minute);
  assert.equal(result.notice.hidden, false);
  assert.match(result.message.textContent, /can’t confirm/);
});

test('a validated saved deadline becomes delayed locally and budget pauses are excluded', async () => {
  const at = Date.parse('2026-11-23T13:16:00Z');
  const interval = 21600;
  const slot = Math.floor(at / 1000 / interval) * interval;
  const schedule = {state: 'current', intervalSeconds: interval, graceSeconds: 3600,
    lastSuccessfulCheckAt: slot - interval + 3600,
    nextCheckDueAt: slot + 17 * 60, alertAfter: slot + 17 * 60 + 3600};
  const report = {...base, evaluatedAt: at / 1000, checkSchedule: schedule, requestBudget: {requestsRemaining: 299}};
  const result = await render(report, {at});
  const afterDeadline = schedule.alertAfter * 1000 - result.now + minute;
  assert.ok(afterDeadline > 0 && afterDeadline < 30 * minute);
  await result.advance(afterDeadline);
  assert.equal(result.requests.length, 1, 'deadline display needs no network request');
  assert.match(result.message.textContent, /updates are delayed/);
  for (const patch of [{state: 'budget-paused'}, {alertAfter: schedule.alertAfter + 1}, {lastSuccessfulCheckAt: '2026-11-22T12:00:00'}]) {
    const paused = await render({...report, checkSchedule: {...schedule, ...patch}}, {at});
    await paused.advance(afterDeadline);
    assert.equal(paused.notice.hidden, true);
  }
  const exhausted = await render({...report, requestBudget: {requestsRemaining: 0}}, {at});
  await exhausted.advance(afterDeadline);
  assert.equal(exhausted.notice.hidden, true);
  const knownDelay = await render({...report, status: 'warning',
    causes: [{code: 'release_check_missed', severity: 'warning'}],
    checkSchedule: {...schedule, alertAfter: 'malformed'}}, {at});
  assert.match(knownDelay.message.textContent, /updates are delayed/, 'invalid optional schedule must not hide a real reported cause');
});

test('old, malformed, inconsistent and unavailable reports never look healthy', async () => {
  for (const report of [
    {...base, evaluatedAt: base.evaluatedAt - 8 * 3600 - 1},
    {...base, evaluatedAt: base.evaluatedAt + 301},
    {...base, evaluatedAt: String(base.evaluatedAt)},
    {...base, evaluatedAt: base.evaluatedAt + 0.5},
    {...base, status: 'normal', causes: [{severity: 'critical'}]},
    {...base, status: 'normal', causes: [{}]},
    {...base, status: 'warning', causes: []},
    {...base, status: 'critical', causes: [{code: 'broken', severity: 'warning'}]},
    {...base, status: 'mystery'}, null,
  ]) {
    const {notice, message} = await render(report);
    assert.equal(notice.hidden, false);
    assert.match(message.textContent, /can’t confirm/);
  }
  const offline = await render(base, {fail: true});
  assert.equal(offline.notice.hidden, false);
  assert.match(offline.message.textContent, /can’t confirm/);
});

test('missing banner performs no request and missing controller stays unconfirmed', async () => {
  const absent = await render(base, {missing: true});
  assert.equal(absent.requests.length, 0);
  const unavailable = await render(base, {withoutController: true});
  assert.equal(unavailable.requests.length, 0);
  assert.match(unavailable.message.textContent, /can’t confirm/);
});
