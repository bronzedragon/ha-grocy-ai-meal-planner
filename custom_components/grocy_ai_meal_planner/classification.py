"""Explicit meal-role classification; never infer suitability from stock or names."""
import re

ROLES = ('Breakfast', 'Lunch', 'Dinner')
NON_MEALS = ('Side dish', 'Dessert', 'Snack', 'Ingredient', 'Sub-recipe', 'Beverage', 'Excluded')
FIELD = 'meal_roles'
TOKENS = {value.casefold(): value for value in (*ROLES, *NON_MEALS)}


def classify(recipe):
    """Return (roles, status) for a Grocy recipe and its meal_roles Userfield."""
    if recipe.get('type') != 'normal':
        return set(), 'non_recipe'
    fields = recipe.get('userfields')
    # Grocy can serialize an empty PHP array as [] instead of {}.
    if fields is None or fields == []:
        return set(), 'unclassified'
    if not isinstance(fields, dict):
        return set(), 'invalid'
    raw = fields.get(FIELD)
    if raw is None or raw == '' or raw == []:
        return set(), 'unclassified'
    if isinstance(raw, str):
        if not raw.strip():
            return set(), 'unclassified'
        values = re.split(r'[,;\n]', raw)
    elif isinstance(raw, list):
        values = raw
    else:
        return set(), 'invalid'
    if any(not isinstance(value, str) or value.strip().casefold() not in TOKENS for value in values):
        return set(), 'invalid'
    tags = {TOKENS[value.strip().casefold()] for value in values}
    roles = tags.intersection(ROLES)
    if tags.intersection(NON_MEALS):
        return set(), 'conflicting' if roles else 'excluded'
    return roles, 'classified' if roles else 'unclassified'


def eligible_ids(recipes, allowlists, *, allow_unclassified=False):
    """Metadata takes precedence; a role allowlist can classify untagged recipes.

    A configured list additionally restricts its role. Invalid, conflicting,
    explicitly excluded or non-normal recipes cannot be rescued by an allowlist.
    """
    result = {role: set() for role in ROLES}
    for recipe in recipes:
        rid = int(recipe['id'])
        roles, status = classify(recipe)
        for role in ROLES:
            allowed = allowlists.get(role)
            if status == 'classified' and role in roles and (allowed is None or rid in allowed):
                result[role].add(rid)
            elif status == 'unclassified' and ((allowed is not None and rid in allowed) or
                                                (allowed is None and allow_unclassified)):
                result[role].add(rid)
    return result


def catalog(recipes, allowlists, *, allow_unclassified=False):
    """Read-only classification report and the effective role allowlists."""
    eligible = eligible_ids(recipes, allowlists, allow_unclassified=allow_unclassified)
    rows = []
    for recipe in sorted(recipes, key=lambda r: (str(r.get('name', '')).casefold(), int(r['id']))):
        rid = int(recipe['id'])
        roles, status = classify(recipe)
        rows.append({'id': rid, 'name': str(recipe.get('name', '')),
                     'classification': status,
                     'tagged_roles': [role for role in ROLES if role in roles],
                     'eligible_roles': [role for role in ROLES if rid in eligible[role]]})
    statuses = {}
    for row in rows:
        status = row['classification']
        statuses[status] = statuses.get(status, 0) + 1
    return {'counts': {role: len(ids) for role, ids in eligible.items()},
            'classification_counts': statuses,
            'allowlist_counts': {role: len(allowlists[role]) if role in allowlists else None for role in ROLES},
            'unclassified_count': sum(row['classification'] == 'unclassified' for row in rows),
            'recipes': rows}
