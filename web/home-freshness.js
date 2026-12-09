(() => {
  const notice = document.getElementById('home-freshness');
  const message = document.getElementById('home-freshness-message');
  if (!notice || !message) return;

  // Refresh only the public monitoring report. Its evidence time, rather than
  // the time this browser downloaded it, determines whether it is current.
  const maxAgeMs = 8 * 60 * 60 * 1000;
  const unknown = 'We can’t confirm the current update status. Check availability with the streaming service.';
  const delayed = 'New-release updates are delayed. Check availability with the streaming service.';
  const attention = 'Some catalogue checks need attention. Check availability with the streaming service.';
  const delayCauses = new Set(['release_check_missed', 'new_feed_stale', 'new_feed_pending_old', 'recent_scan_expired_window']);
  let accepted = null;
  let confirmed = false;

  function show(text) {
    if (message.textContent !== text) message.textContent = text;
    notice.hidden = false;
  }

  function current(report, now) {
    const evaluated = report?.evaluatedAt * 1000;
    return Number.isSafeInteger(report?.evaluatedAt) && report.evaluatedAt > 0 && report.evaluatedAt <= 4102444800 &&
      evaluated <= now + 300000 && now - evaluated <= maxAgeMs;
  }

  function timestamp(value) {
    if (typeof value === 'string') {
      if (!/(?:Z|[+-]\d{2}:\d{2})$/i.test(value)) return null;
      value = Date.parse(value) / 1000;
    }
    return Number.isSafeInteger(value) && value > 0 && value <= 4102444800 ? value : null;
  }

  function savedDeadline(report) {
    const schedule = report.checkSchedule;
    if (!schedule || !['current', 'overdue'].includes(schedule.state) || report.requestBudget?.requestsRemaining === 0 ||
        ![21600, 43200, 86400].includes(schedule.intervalSeconds)) return null;
    const checked = timestamp(schedule.lastSuccessfulCheckAt);
    const due = timestamp(schedule.nextCheckDueAt);
    const deadline = timestamp(schedule.alertAfter);
    const grace = schedule.graceSeconds;
    // The server supplies the deadline. Check its consistency without creating
    // a successful check or rebuilding the collector's fixed-slot schedule.
    if (checked === null || checked > report.evaluatedAt || due === null || deadline === null || due <= checked ||
        due - checked > 2 * schedule.intervalSeconds || !Number.isSafeInteger(grace) || grace < 0 ||
        grace > schedule.intervalSeconds || deadline !== due + grace) return null;
    return deadline * 1000;
  }

  function render() {
    const now = Date.now();
    if (!confirmed || !accepted || !current(accepted, now)) {
      show(unknown);
      return;
    }
    const deadline = savedDeadline(accepted);
    if ((deadline !== null && now > deadline) || accepted.causes.some(cause => delayCauses.has(cause.code))) {
      show(delayed);
    } else if (accepted.status === 'normal') {
      notice.hidden = true;
    } else {
      show(attention);
    }
  }

  function validate(report, previous) {
    const causes = report?.causes;
    if (report?.schemaVersion !== 1 || !current(report, Date.now()) ||
        !['normal', 'warning', 'critical'].includes(report.status) || !Array.isArray(causes) ||
        causes.some(cause => !cause || typeof cause.code !== 'string' || !cause.code || !['warning', 'critical'].includes(cause.severity)) ||
        report.status !== (causes.some(cause => cause.severity === 'critical') ? 'critical' : causes.length ? 'warning' : 'normal') ||
        (previous && report.evaluatedAt < previous.evaluatedAt)) {
      throw new Error('No current update report');
    }
  }

  const refresh = globalThis.OTTScoutPublicRefresh;
  if (!refresh || typeof refresh.create !== 'function') {
    show(unknown);
    return;
  }
  refresh.create({
    url: '/data/catalogue-health.json',
    timeoutMs: 5000,
    validate,
    onData: report => { accepted = report; confirmed = true; render(); },
    onError: () => { confirmed = false; render(); },
    onTick: render,
  });
})();
