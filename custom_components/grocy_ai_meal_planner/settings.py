"""Configuration normalization and planning policy, independent of HA."""
from urllib.parse import urlsplit
import json

ROLES = ('Breakfast', 'Lunch', 'Dinner')
DEFAULT_LLM_TIMEOUT = 300
MIN_LLM_TIMEOUT = 60
MAX_LLM_TIMEOUT = 900
DEFAULTS = {'model': 'qwen2.5:1.5b', 'servings': 3, 'planning_days': 21,
            'weekday_sections': ['Dinner'], 'weekend_sections': list(ROLES),
            'preferences': '', 'recipe_ids': {}, 'llm_timeout': DEFAULT_LLM_TIMEOUT,
            'provider': 'ollama', 'ai_task_entity': '', 'llm_url': 'http://localhost:11434',
            'planning_strategy': 'sequential'}


def clean_url(value):
    value = value.strip().rstrip('/')
    parsed = urlsplit(value)
    if (parsed.scheme not in ('http', 'https') or not parsed.hostname
            or parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise ValueError('Use an HTTP(S) base URL without credentials, query or fragment')
    return value


def grocy_base(value):
    base = clean_url(value)
    return base if base.endswith('/api') else base + '/api'


def llm_base(value):
    base = clean_url(value)
    return base[:-4] if base.endswith('/api') else base


def effective_settings(data, options):
    merged = {**DEFAULTS, **data, **options}
    # Older versions allowed longer timeouts. Keep valid settings and use the
    # new default for obsolete or malformed persisted values without blocking setup.
    try:
        merged['llm_timeout'] = inference_timeout(merged['llm_timeout'])
    except ValueError:
        merged['llm_timeout'] = DEFAULT_LLM_TIMEOUT
    return merged


def inference_timeout(value):
    """Validate the total inference deadline in whole seconds."""
    if isinstance(value, bool):
        raise ValueError('Invalid inference timeout')
    try:
        timeout = int(value)
    except (TypeError, ValueError, OverflowError) as err:
        raise ValueError('Invalid inference timeout') from err
    if (not isinstance(value, str) and timeout != value) or not MIN_LLM_TIMEOUT <= timeout <= MAX_LLM_TIMEOUT:
        raise ValueError('Inference timeout must be between 60 and 900 seconds')
    return timeout


def normalize_provider(values, current):
    """Explicit provider selection; preserve the inactive provider's configuration."""
    provider = values.get('provider', current.get('provider', 'ollama'))
    if provider not in ('ollama', 'ha_ai_task'):
        raise ValueError('Unknown inference provider')
    entity = values.get('ai_task_entity', current.get('ai_task_entity', '')).strip()
    url = values.get('llm_url', current.get('llm_url', DEFAULTS['llm_url'])).strip()
    if provider == 'ha_ai_task':
        import re
        if not re.fullmatch(r'ai_task\.[a-z0-9_]+', entity):
            raise ValueError('Select an AI Task entity')
    else:
        url = llm_base(url)
    return {'provider': provider, 'ai_task_entity': entity, 'llm_url': url}


def section_catalog(rows):
    if not isinstance(rows, list):
        raise ValueError('Invalid section response')
    return {int(row['id']): str(row['name']) for row in rows if row.get('name')}


def resolve_sections(rows, configured):
    names = section_catalog(rows)
    mapping = {role: int(configured[role]) for role in ROLES}
    if len(set(mapping.values())) != len(ROLES) or not set(mapping.values()) <= names.keys():
        raise ValueError('Meal sections must be distinct and currently exist')
    return mapping, names


def default_mapping(names):
    return {role: next((str(i) for i, name in names.items() if name.casefold() == role.casefold()), '')
            for role in ROLES}


def model_names(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get('models'), list):
        raise ValueError('Invalid installed-model response')
    names = set()
    for model in payload['models']:
        name = model if isinstance(model, str) else model.get('name') or model.get('model')
        if isinstance(name, str) and name.strip():
            names.add(name.strip())
    return sorted(names)


def parse_allowlists(value):
    raw = json.loads(value or '{}')
    if not isinstance(raw, dict):
        raise ValueError('Recipe allowlists must be an object')
    for role, ids in raw.items():
        if role not in ROLES or not isinstance(ids, list) or any(type(i) is not int or i <= 0 for i in ids):
            raise ValueError('Recipe allowlists must map meal roles to positive recipe IDs')
    return raw


def planning_strategy(value, provider):
    if value not in ('sequential', 'direct') or (value == 'direct' and provider != 'ha_ai_task'):
        raise ValueError('Direct planning requires Home Assistant AI Task')
    return value


def normalize_policy(values, names, models):
    mapping = {role: int(values[role.lower() + '_section']) for role in ROLES}
    resolve_sections([{'id': i, 'name': n} for i, n in names.items()], mapping)
    if values['model'] not in models:
        raise ValueError('Model is not installed')
    weekday = values['weekday_sections']
    weekend = values['weekend_sections']
    if (not set(weekday) <= set(ROLES) or not set(weekend) <= set(ROLES)
            or not (weekday or weekend)):
        raise ValueError('Choose at least one eligible meal')
    if not 1 <= int(values['servings']) <= 20 or not 1 <= int(values['planning_days']) <= 42:
        raise ValueError('Invalid servings or planning horizon')
    return {'model': values['model'], 'section_ids': mapping,
            'planning_strategy': planning_strategy(values.get('planning_strategy', 'sequential'), values.get('provider', 'ollama')),
            'servings': int(values['servings']), 'planning_days': int(values['planning_days']),
            'llm_timeout': inference_timeout(values.get('llm_timeout', DEFAULT_LLM_TIMEOUT)),
            'weekday_sections': [role for role in ROLES if role in weekday],
            'weekend_sections': [role for role in ROLES if role in weekend],
            'preferences': values.get('preferences', ''),
            'recipe_ids': parse_allowlists(values.get('recipe_ids_json', '{}'))}
