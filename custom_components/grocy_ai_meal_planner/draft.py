"""Pure helpers for chronological generation checkpoints."""
from copy import deepcopy

ROLES = ('Breakfast', 'Lunch', 'Dinner')


def draft_settings(cfg):
    """Snapshot only planning settings; never persist credentials or endpoints here."""
    snapshot = deepcopy({key: cfg[key] for key in ('model', 'servings', 'planning_days',
        'weekday_sections', 'weekend_sections', 'section_ids', 'preferences', 'recipe_ids')})
    # Preserve compatibility with existing Ollama checkpoints, but bind AI Task drafts
    # to the selected entity and prevent silently changing inference providers.
    if cfg.get('provider') == 'ha_ai_task':
        snapshot.update(provider='ha_ai_task', ai_task_entity=cfg['ai_task_entity'])
        if cfg.get('planning_strategy') == 'direct':
            snapshot['planning_strategy'] = 'direct'
    return snapshot


def ordered_targets(targets, section_map):
    order = {section_map[role]: index for index, role in enumerate(ROLES)}
    return sorted(set(targets), key=lambda target: (target[0], order[target[1]]))


def reusable_entries(entries, targets, roles, names, recipes, allowlists, servings):
    """Retain only still-empty slots whose saved recipe and mapping remain valid."""
    wanted = set(targets)
    result = {}
    for row in entries:
        key = (row['day'], row['section_id'])
        if key not in wanted:
            continue
        role = roles[key[1]]
        rid = row['recipe_id']
        recipe = recipes.get(rid)
        allowed = allowlists.get(role)
        if (not recipe or recipe.get('type') != 'normal' or
                str(recipe['name'])[:100] != row['recipe'] or
                row['role'] != role or row['section'] != names[key[1]] or
                row['recipe_servings'] != servings or
                (allowed is not None and rid not in allowed)):
            continue
        result[key] = row
    return result


def progress(targets, entries, current):
    completed = {(r['day'], r['section_id']) for r in entries} & set(targets)
    return {'total': len(targets), 'completed': len(completed),
            'remaining': len(targets)-len(completed),
            'current_date': current[0] if current else None,
            'current_meal': current[1] if current else None}
