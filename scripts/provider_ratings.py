"""Pure validation for ratings already included in provider Show responses.

The provider documents an integer from 0 to 100, averaged from several online
sources. This is not an IMDb score. No function here performs any network I/O.
"""

PROVIDER_RATING_SOURCE = 'Movie of the Night'


def provider_rating(score, checked_at):
    """Normalize a raw provider score without guessing/coercing missing data."""
    if type(score) is not int or not 0 <= score <= 100 or type(checked_at) is not int or checked_at <= 0:
        return None
    return {'score': score, 'scale': 100, 'source': PROVIDER_RATING_SOURCE, 'checkedAt': checked_at}


def validate_provider_rating(value, now):
    """Return a clean, source-bound cached rating, or None for invalid data."""
    if (not isinstance(value, dict) or value.get('source') != PROVIDER_RATING_SOURCE
            or type(value.get('scale')) is not int or value['scale'] != 100):
        return None
    rating = provider_rating(value.get('score'), value.get('checkedAt'))
    return rating if rating is not None and rating['checkedAt'] <= now else None
