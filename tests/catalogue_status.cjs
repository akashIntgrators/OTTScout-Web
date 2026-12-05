const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const code = fs.readFileSync('web/catalogue-status.js', 'utf8');
const now = Date.parse('2026-11-20T18:00:00Z');
function fixture(evaluated, alertAfter) {
  let clock = now, interval;
  const heading = {textContent: 'Updates are within the current target'};
  const explanation = {textContent: 'Earlier report'};
  const report = {dataset: {statusEvaluated: String(evaluated / 1000), statusAlertAfter: alertAfter}};
  vm.runInNewContext(code, {Date: {now: () => clock}, Number,
    document: {querySelector: () => report, getElementById: id => id === 'freshness-heading' ? heading : explanation},
    window: {setInterval: callback => {interval = callback;}}});
  return {heading, explanation, advance: milliseconds => {clock += milliseconds; interval();}};
}
const current = fixture(now - 3600000);
assert.equal(current.heading.textContent, 'Updates are within the current target');
current.advance(8 * 3600000);
assert.equal(current.heading.textContent, 'The status check is overdue');
assert.equal(fixture(now - 9 * 3600000).heading.textContent, 'The status check is overdue');
assert.equal(fixture(now + 600000).heading.textContent, 'The status check is overdue');
assert.equal(fixture(0).heading.textContent, 'The status check is overdue');

const deadline = now / 1000 + 3600;
const scheduled = fixture(now - 3600000, String(deadline));
assert.equal(scheduled.heading.textContent, 'Updates are within the current target');
scheduled.advance(3600000);
assert.equal(scheduled.heading.textContent, 'Updates are within the current target', 'grace has not passed at the exact deadline');
scheduled.advance(1);
assert.equal(scheduled.heading.textContent, 'The new-release check is overdue', 'an open page detects a missed deadline before the report expires');
assert.match(scheduled.explanation.textContent, /saved report/);
assert.match(scheduled.explanation.textContent, /coverage is unconfirmed/);
assert.match(scheduled.explanation.textContent, /alerts update when the monitor runs/);
scheduled.advance(8 * 3600000);
assert.equal(scheduled.heading.textContent, 'The status check is overdue', 'old reports take priority over their saved deadline');

assert.equal(fixture(now - 3600000, String(now / 1000 - 1)).heading.textContent, 'The new-release check is overdue');
for (const evaluated of [0, NaN, Infinity, now + 600000, now - 9 * 3600000]) {
  assert.equal(fixture(evaluated, String(now / 1000 - 1)).heading.textContent, 'The status check is overdue');
}
for (const invalid of [undefined, '', 'invalid', '0', '-1', 'Infinity', 'NaN', '1795194000.5', '4102444801']) {
  assert.equal(fixture(now - 3600000, invalid).heading.textContent, 'Updates are within the current target', 'unvalidated deadlines are not used');
}
console.log('Public status detects saved overdue deadlines without a job, then prioritises expired reports.');
