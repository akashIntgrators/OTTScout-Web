(() => {
  const report = document.querySelector('[data-status-evaluated]');
  const heading = document.getElementById('freshness-heading');
  const explanation = document.getElementById('freshness-explanation');
  if (!report || !heading || !explanation) return;
  const check = () => {
    const evaluatedSeconds = Number(report.dataset.statusEvaluated);
    const evaluated = evaluatedSeconds * 1000;
    const now = Date.now();
    if (!Number.isSafeInteger(evaluatedSeconds) || evaluatedSeconds <= 0 || evaluatedSeconds > 4102444800 ||
        evaluated > now + 300000 || now - evaluated > 8 * 3600000) {
      heading.textContent = 'The status check is overdue';
      explanation.textContent = 'This report is too old to confirm current release coverage. Check the open update alerts on GitHub.';
      return;
    }
    const alertAfter = Number(report.dataset.statusAlertAfter);
    if (Number.isSafeInteger(alertAfter) && alertAfter > 0 && alertAfter <= 4102444800 && now > alertAfter * 1000) {
      heading.textContent = 'The new-release check is overdue';
      explanation.textContent = 'The release-check deadline in this saved report has passed, including scheduling grace. Current release coverage is unconfirmed. GitHub issue alerts update when the monitor runs.';
    }
  };
  check();
  window.setInterval(check, 60000);
})();
