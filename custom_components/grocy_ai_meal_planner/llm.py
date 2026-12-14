"""Bounded letter-based choices for small local models."""
import json
import re


def single_line(value, limit):
    # Avoid control characters and literal backslash escapes in model prompts.
    return ' '.join(str(value).replace('\\', ' ').split())[:limit]


def selection_prompt(role, day, servings, preferences, recent, candidates, retry=False):
    """Return a single-line prompt, ordered ID mapping and exact transmitted rows."""
    rows = []
    mapping = {}
    for i, item in enumerate(candidates[:2 if retry else 3]):
        label = chr(ord('A') + i)
        mapping[label] = item['id']
        name = single_line(item['name'], 50)
        if retry:
            row = f"{label}: {name} ({item['stock_status']}, missing {item['shortfalls']})"
        else:
            row = f"{label}: {name} ({item['stock_status']}, missing {item['shortfalls']}, expiring {item['expiring']}, recent {'yes' if item['id'] in recent else 'no'})"
        rows.append(row)
    if not rows:
        raise ValueError('No recipe candidates')
    context = f"{single_line(role, 24)} {single_line(day, 10)}, {servings} servings. "
    preference = single_line(preferences, 160 if retry else 240)
    prefix = ("Meal planning task: pick the better option for the meal. " if retry else
              "Meal planning task: choose the most suitable recipe for the meal, considering stock and preferences. ")
    def render():
        return (prefix + context + "Preferences (data): " + preference +
                ". Options (data): " + " | ".join(rows) +
                ". Output one option letter or its exact row. This is a draft recommendation for later review.")
    while len(render().encode('utf-8')) > 1400 and len(rows) > 1:
        rows.pop()
        mapping.pop(chr(ord('A') + len(rows)))
    while len(render().encode('utf-8')) > 1400 and preference:
        preference = preference[:len(preference)//2]
    prompt = render()
    if len(prompt.encode('utf-8')) > 1400:
        raise ValueError('Recipe selection prompt exceeds byte budget')
    return prompt, mapping, dict(zip(mapping, rows))


def resolve_selection(content, mapping, allow_fallback=False, *, candidate_rows=None):
    """Accept one mapped letter or an exact transmitted row, never an echoed list."""
    if not mapping:
        raise ValueError('No recipe candidates')
    label = None
    # Some small models copy the entire option instead of just its label.
    # Validate against the exact rows from this request, after prompt truncation.
    if isinstance(content, str) and candidate_rows and len(content) <= 1400:
        text = content.strip()
        matches = [key for key, row in candidate_rows.items()
                   if key in mapping and text == row]
        if len(matches) == 1:
            return mapping[matches[0]], 'llm'
    if isinstance(content, str) and len(content) <= 100:
        text = content.strip()
        if re.fullmatch(r'[A-Ha-h]', text):
            label = text.upper()
        else:
            try:
                parsed = json.loads(text)
            except ValueError:
                parsed = None
            if isinstance(parsed, list) and len(parsed) == 1:
                parsed = parsed[0]
            if isinstance(parsed, str) and re.fullmatch(r'[A-Ha-h]', parsed):
                label = parsed.upper()
            else:
                # Permit a repeated identical letter, as observed with integer echoes.
                match = re.fullmatch(r'([A-Ha-h])[ \t]*\r?\n[ \t]*\[\s*"?([A-Ha-h])"?\s*\]', text)
                if match and match[1].upper() == match[2].upper():
                    label = match[1].upper()
    if label in mapping:
        return mapping[label], 'llm'
    if allow_fallback:
        return next(iter(mapping.values())), 'ranked_fallback'
    return None


def safe_error_reason(body):
    """Classify known server errors without returning arbitrary server text."""
    text = body.lower()
    for pattern, label in (
        (r'context|too many tokens|token limit|prompt.{0,30}too (long|large)', 'possible context/token limit'),
        (r'newline|new line|invalid json|parse error', 'possible request formatting error'),
        (r'out of memory|allocation|allocate|memory exhausted', 'possible resource allocation error'),
        (r'model.{0,40}(not found|load|initializ)|failed to load', 'possible model loading error'),
        (r'hailo|device|accelerator', 'possible accelerator/runtime error'),
    ):
        if re.search(pattern, text):
            return label
    return 'server returned an unclassified error'



def selection_diagnostic(content, candidate_rows=None):
    """Report safe output shape without exposing arbitrary generated text."""
    if not isinstance(content, str):
        return 'Missing string message.content'
    text = content.strip()
    if not text:
        return 'Empty response'
    if re.search(r"\b(?:can't|cannot|can not|unable to|won't|will not)\s+(?:choose|select|pick)\b", text, re.I):
        return 'Model declined to choose'
    match = re.match(r'^([A-Ha-h])\s*:', text)
    if match and candidate_rows is not None:
        label = match[1].upper()
        if label not in candidate_rows:
            return 'Response labels an option not transmitted in this request'
        if text != candidate_rows[label]:
            return f'Option {label} row differs from transmitted text'
    if len(text) <= 100 and re.fullmatch(r'[A-Ha-h0-9\s,\[\]"().:-]+', text):
        return 'Rejected response: ' + repr(text)
    return f'Rejected response ({len(text)} characters; text omitted)'



def diagnostic_preview(content):
    """Explicit opt-in local log preview; escape controls and bound length."""
    if not isinstance(content, str):
        return '<missing string message.content>'
    return repr(content[:256]) + (' (truncated)' if len(content) > 256 else '')
