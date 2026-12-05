"""Shared UTC collector periods and delivery grace; no network or state writes."""

HOUR = 3600
COLLECTOR_MINUTE = 17
GRACE_SECONDS = HOUR
INTERVALS = (6 * HOUR, 12 * HOUR, 24 * HOUR)


def release_check_schedule(checked_at, now, interval):
    """A late check satisfies its UTC period, not a new sliding interval.

    ``dueAt`` is the next primary cron time; ``alertAfter`` includes the
    delivery grace. All timestamps are integer UTC epoch seconds.
    """
    if (type(now) is not int or not 0 < now <= 4102444800 or type(checked_at) is not int
            or not 0 < checked_at <= now or type(interval) is not int or interval not in INTERVALS):
        raise ValueError('Invalid release check schedule evidence')
    slot = checked_at // interval * interval
    next_slot = slot + interval
    due_at = next_slot + COLLECTOR_MINUTE * 60
    alert_after = due_at + GRACE_SECONDS
    overdue = max(0, now - alert_after)
    return {'slot': slot, 'nextSlot': next_slot, 'dueAt': due_at,
            'alertAfter': alert_after, 'overdueSeconds': overdue,
            'state': 'overdue' if overdue else 'within-cadence'}
