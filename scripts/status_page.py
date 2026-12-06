"""Readable public freshness status, separate from movie discovery screens."""
from datetime import datetime, timedelta, timezone
from html import escape
import json
try:
    from scripts.catalogue_health import timestamp
    from scripts.schedule_policy import release_check_schedule
except ModuleNotFoundError:
    from catalogue_health import timestamp
    from schedule_policy import release_check_schedule

IST = timezone(timedelta(hours=5, minutes=30))
SOURCE_NAMES = {'sony-movies': 'SonyLIV movies', 'sony-series': 'SonyLIV series', 'netflix-tudum': 'Netflix announcements'}


def _alert_after(schedule, budget, evaluated):
    """Expose only the saved, consistent deadline; never infer a provider check."""
    if schedule.get('state') not in ('current', 'overdue') or budget.get('requestsRemaining') == 0:
        return 0
    try:
        policy = release_check_schedule(timestamp(schedule.get('lastSuccessfulCheckAt')), evaluated,
                                        schedule.get('intervalSeconds'))
    except ValueError:
        return 0
    deadline = timestamp(schedule.get('alertAfter'))
    if deadline != policy['alertAfter'] or timestamp(schedule.get('nextCheckDueAt')) != policy['dueAt']:
        return 0
    return deadline


def _date(value):
    try:
        if value is None or value == 0 or (type(value) in (int, float) and value < 0):
            return 'Not confirmed'
        date = datetime.fromtimestamp(value, timezone.utc) if type(value) in (int, float) else datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return date.astimezone(IST).strftime('%d %B, %I:%M %p IST')
    except (ValueError, TypeError, OverflowError):
        return 'Not confirmed'


def render_status(root):
    path = root / 'data/catalogue-health.json'
    try:
        value = json.loads(path.read_text()) if path.exists() else {}
        if not isinstance(value, dict): value = {}
    except (ValueError, OSError):
        value = {}
    status = value.get('status', 'unknown')
    title = {'normal': 'Updates are within the current target', 'warning': 'Some release updates need attention',
             'critical': 'Release updates are delayed'}.get(status, 'Freshness has not been confirmed')
    evaluated = value.get('evaluatedAt')
    evaluated = evaluated if type(evaluated) is int and evaluated > 0 else 0
    feed = value.get('newFeed') if isinstance(value.get('newFeed'), dict) else {}
    newest = feed.get('latestNewCheck') if isinstance(feed.get('latestNewCheck'), dict) else {}
    recent = feed.get('recentScan') if isinstance(feed.get('recentScan'), dict) else {}
    completed_recent = recent.get('lastCompleted') if isinstance(recent.get('lastCompleted'), dict) else {}
    heartbeat = value.get('heartbeat') if isinstance(value.get('heartbeat'), dict) else {}
    budget = value.get('requestBudget') if isinstance(value.get('requestBudget'), dict) else {}
    schedule = value.get('checkSchedule') if isinstance(value.get('checkSchedule'), dict) else {}
    alert_after = _alert_after(schedule, budget, evaluated)
    collector = value.get('collector') if isinstance(value.get('collector'), dict) else {}
    attempt = collector.get('latestAttempt') if isinstance(collector.get('latestAttempt'), dict) else {}
    interval = schedule.get('intervalSeconds')
    cadence = str(interval // 3600) + ' hours' if type(interval) is int and interval in (21600, 43200, 86400) else 'Not confirmed'
    attempt_status = {'success':'Succeeded', 'limited':'Limited by request budget', 'failed':'Failed'}.get(attempt.get('status'), 'Not confirmed')
    discovery = value.get('officialDiscovery') if isinstance(value.get('officialDiscovery'), dict) else {}
    causes = value.get('causes') if isinstance(value.get('causes'), list) else []
    source_items = discovery.get('sources', [])
    if isinstance(source_items, dict):
        source_items = [{'id': key, **row} for key, row in source_items.items() if isinstance(row, dict)]
    sources = []
    for row in source_items if isinstance(source_items, list) else []:
        if not isinstance(row, dict): continue
        name = str(row.get('name') or SOURCE_NAMES.get(row.get('id')) or row.get('platform') or 'Official source')
        state = str(row.get('status') or 'unconfirmed').replace('_', ' ')
        date = _date(row.get('lastSuccessAt'))
        if row.get('status') == 'paused' and row.get('pauseReason') == 'permission-required':
            sources.append('<li><strong>' + escape(name) + '</strong> — paused pending permission. Previous successful check: ' + escape(date) + '.</li>')
        else:
            sources.append('<li><strong>' + escape(name) + '</strong> — ' + escape(state) + '. Last successful check: ' + escape(date) + '.</li>')
    issues = ''
    for row in causes:
        if not isinstance(row, dict):
            continue
        source = SOURCE_NAMES.get(str(row.get('code', '')).split(':')[-1])
        message = str(row.get('message', 'An update check needs attention.'))
        issues += '<li>' + escape((source + ': ' if source else '') + message) + '</li>'
    content = ('<section class="status-summary" data-status-evaluated="' + str(evaluated)
        + '" data-status-alert-after="' + str(alert_after) + '">'
        '<h2 id="freshness-heading" aria-live="polite">' + escape(title) + '</h2>'
        '<p id="freshness-explanation">' + escape(str(value.get('summary') or 'No current monitoring report is available.')) + '</p>'
        '<p>Report checked: <time>' + escape(_date(evaluated)) + '</time>. This page uses India time.</p></section>'
        '<dl class="status-facts"><dt>New-release feed complete through</dt><dd>' + escape(_date(feed.get('completedThrough'))) + '</dd>'
        '<dt>Newest-first page checked</dt><dd>' + escape(_date(newest.get('checkedAt'))) + '</dd>'
        '<dt>Recent release window covered through</dt><dd>' + escape(_date(completed_recent.get('to'))) + '</dd>'
        '<dt>Current affordable check interval</dt><dd>' + escape(cadence) + '</dd>'
        '<dt>Next new-release check due</dt><dd>' + escape(_date(schedule.get('nextCheckDueAt'))) + '</dd>'
        '<dt>Latest validated release-page progress</dt><dd>' + escape(_date(feed.get('lastProgressAt'))) + '</dd>'
        '<dt>Latest provider collection attempt</dt><dd>' + escape(_date(attempt.get('at'))) + ' · ' + escape(attempt_status) + '</dd>'
        '<dt>Latest collector workflow</dt><dd>' + escape(_date(heartbeat.get('lastRunAt'))) + '</dd>'
        '<dt>Streaming requests used this UTC month</dt><dd>' + escape(str(budget.get('requestsUsed', 'Unconfirmed'))) + ' / '
        + escape(str(budget.get('monthlyLimit', '400'))) + '</dd></dl>'
        '<h2>What needs attention</h2>' + ('<ul>' + issues + '</ul>' if issues else '<p>No freshness incident is recorded in this report.</p>')
        + '<p><a href="https://github.com/akashIntgrators/OTTScout-Web/issues">Open update alerts on GitHub</a> · <a href="/data/catalogue-health.json">Read the status data</a></p>'
        '<p>Missing a movie or found incorrect details? <a href="/corrections/">Send a catalogue correction for review</a>.</p>'
        '<h2>Automatic official-source checks</h2>' + ('<ul>' + ''.join(sources) + '</ul>' if sources else '<p>Official-source checks have not been confirmed.</p>')
        + '<h2>How to read this status</h2><p>A completed job does not prove that every movie has been collected. Newest-first checks prioritise recent additions; older pages continue from their saved position when the budget permits. The complete-through time advances only when the entire chronological window is finished.</p>'
        '<p>The preferred check interval is six hours. The protected monthly budget can reduce this to twelve or twenty-four hours. Checks use fixed UTC slots, with one hour of scheduling grace after the next due time. Republishing the website or running the monitor does not count as a new provider check.</p>'
        '<p>Recent-window coverage is confirmed only by finishing its saved pages or reaching changes already covered by the complete chronological feed. An unfinished or expired recent query remains a recorded gap. This does not certify that the provider lists every OTT release.</p>'
        '<p>SonyLIV website scraping is paused until permission is obtained. Netflix automatic discovery remains blocked. Reviewed corrections are a separate path and never become public catalogue facts merely because someone submits a report.</p>'
        '<p>Missing language, original-language or availability evidence stays unverified. Coverage remains partial; unsupported sources and gaps are recorded rather than labelled as checked.</p>'
        '<p>Fresh releases take priority over older imports. Every streaming request, including a failed attempt, shares the enforced monthly and per-run limits. Official website checks and this status page make no streaming-provider or TMDB API calls.</p>'
        '<p>GitHub issue alerts stay open while a freshness incident remains and close after recovery. Issue alerts require the monitor to run. Both the monitor and collector execute on GitHub Actions; a configured independent hourly backup from cron-job.org can start the monitor without GitHub\'s scheduled trigger. This page can show a passed release-check deadline from its saved report even if neither job runs. GitHub notification delivery depends on your repository notification settings.</p>'
        '<script src="/web/catalogue-status.js?v=2" defer></script>')
    return content
