"""Pure planning and validation helpers."""
from datetime import date, timedelta
import json
import re

PLANNING_DAYS = 21
WEEKDAY_SECTIONS = ('Dinner',)
WEEKEND_SECTIONS = ('Breakfast', 'Lunch', 'Dinner')


def required_sections(day, weekday=WEEKDAY_SECTIONS, weekend=WEEKEND_SECTIONS):
    return weekday if day.weekday() < 5 else weekend


def slots(start, days, section_map, existing, weekday=WEEKDAY_SECTIONS, weekend=WEEKEND_SECTIONS):
    """Return only missing eligible (ISO date, section ID) pairs."""
    occupied = {(str(r['day'])[:10], int(r['section_id'])) for r in existing}
    result = []
    for i in range(days):
        day = start + timedelta(days=i)
        for name in required_sections(day, weekday, weekend):
            sid = section_map[name]
            if (day.isoformat(), sid) not in occupied:
                result.append((day.isoformat(), sid))
    return result


def parse_choices(text, count, allowed):
    text = text.strip()
    match = re.fullmatch(r'\x60\x60\x60(?:json)?\s*(.*?)\s*\x60\x60\x60', text, re.S)
    if match:
        text = match.group(1)
    choices = json.loads(text)
    if (not isinstance(choices, list) or len(choices) != count or
            any(type(x) is not int or x not in allowed for x in choices)):
        raise ValueError('LLM returned invalid recipe selections')
    return choices


def recipe_catalog(recipes, positions, stock, products, today):
    """Heuristic only: direct ingredient presence, not quantity fulfillment."""
    available, expiring = set(), set()
    for row in stock:
        if float(row.get('amount') or 0) <= 0:
            continue
        pid = int(row['product_id'])
        available.add(pid)
        try:
            expiry = date.fromisoformat(str(row.get('best_before_date'))[:10])
            if today <= expiry <= today + timedelta(days=7):
                expiring.add(pid)
        except ValueError:
            pass
    names = {int(p['id']): str(p['name'])[:70] for p in products}
    ingredients = {}
    for p in positions:
        if p.get('product_id') is not None:
            ingredients.setdefault(int(p['recipe_id']), set()).add(int(p['product_id']))
    catalog = {}
    for r in recipes:
        if r.get('type') != 'normal':
            continue
        rid = int(r['id'])
        ids = ingredients.get(rid, set())
        catalog[rid] = {'id': rid, 'name': str(r['name'])[:100],
                        'ingredients': [names.get(i, str(i)) for i in sorted(ids)][:10],
                        'present': len(ids & available), 'total': len(ids),
                        'expiring': len(ids & expiring)}
    return catalog


def shortlist(catalog, allowed, recent, limit=16):
    def rank(r):
        return (r['id'] in recent, -r['expiring'],
                -(r['present'] / max(1, r['total'])), r['id'])
    return sorted((r for i, r in catalog.items() if not allowed or i in allowed), key=rank)[:limit]
