"""Deterministic constraints independent of the language model."""
from datetime import date, timedelta


def recent_ids(entries, day):
    """Exclude recipes scheduled on the same day or preceding six dates."""
    current = date.fromisoformat(day)
    earliest = (current - timedelta(days=6)).isoformat()
    result = set()
    for row in entries:
        try:
            scheduled = str(row['day'])[:10]
            if earliest <= scheduled <= day and row.get('recipe_id'):
                result.add(int(row['recipe_id']))
        except (KeyError, TypeError, ValueError):
            continue
    return result


def can_fallback(opt_in, allowlists, role):
    """A fallback must have explicit authorization and known meal suitability."""
    return bool(opt_in and allowlists.get(role))


def all_fallback(entries):
    return bool(entries) and all(row.get('selection_source') == 'ranked_fallback' for row in entries)
