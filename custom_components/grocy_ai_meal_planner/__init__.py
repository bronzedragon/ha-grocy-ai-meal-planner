"""Grocy AI Meal Planner config-entry lifecycle and approval services."""
import asyncio
from datetime import date, timedelta
import json
import logging
import uuid
import aiohttp
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import SupportsResponse
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_send
from .settings import (grocy_base, llm_base, effective_settings, resolve_sections,
                       inference_timeout, DEFAULT_LLM_TIMEOUT, planning_strategy)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from .planner import (PLANNING_DAYS, WEEKEND_SECTIONS, required_sections,
                      slots)
from .inventory import Inventory
from .llm import selection_prompt, safe_error_reason, resolve_selection, selection_diagnostic, diagnostic_preview
from .quality import recent_ids, can_fallback, all_fallback
from .draft import draft_settings, ordered_targets, reusable_entries, progress
from .classification import eligible_ids, catalog
from .ai_task_provider import (task_payload, validate_task_response,
                               NoSuitableRecipe, candidate_summary)
from .direct import (build_payload as direct_payload, validate_response as validate_direct,
                     DirectAbstention, DirectConstraintError)

DOMAIN = 'grocy_ai_meal_planner'
_LOGGER = logging.getLogger(__name__)
SIGNAL = DOMAIN + '_updated'
SERVICES = ('generate', 'approve', 'reject', 'acknowledge_reconciliation', 'discard_draft', 'recipe_catalog')
CONFIG_SCHEMA = vol.Schema({DOMAIN: vol.Schema({
    vol.Required('grocy_url'): cv.url,
    vol.Required('grocy_api_key'): cv.string,
    vol.Required('llm_url'): cv.url,
    vol.Optional('model', default='qwen2.5:1.5b'): cv.string,
    vol.Optional('llm_timeout', default=DEFAULT_LLM_TIMEOUT): inference_timeout,
    vol.Optional('servings', default=3): vol.All(vol.Coerce(int), vol.Range(min=1,max=20)),
    vol.Optional('recipe_ids', default={}): {cv.string: [vol.Coerce(int)]},
    vol.Optional('preferences', default=''): cv.string,
})}, extra=vol.ALLOW_EXTRA)

async def async_setup(hass, config):
    if DOMAIN in config and not hass.config_entries.async_entries(DOMAIN):
        hass.async_create_task(hass.config_entries.flow.async_init(
            DOMAIN, context={'source': config_entries.SOURCE_IMPORT},
            data=dict(config[DOMAIN])))
    return True


async def async_setup_entry(hass, entry):
    """Use one config entry and preserve the original proposal storage key."""
    if any(e.entry_id != entry.entry_id for e in hass.config_entries.async_entries(DOMAIN)):
        raise HomeAssistantError('Only one Grocy AI Meal Planner entry is supported.')
    cfg = effective_settings(entry.data, entry.options)
    session = async_get_clientsession(hass)
    store = Store(hass, 1, DOMAIN)
    state = await store.async_load() or {'status':'idle'}
    lock = asyncio.Lock()
    headers = {'GROCY-API-KEY':cfg['grocy_api_key'], 'Accept':'application/json'}
    base = grocy_base(cfg['grocy_url'])
    runtime = {'state': state, 'lock': lock, 'active': True, 'generating': False}
    entry.runtime_data = runtime

    def require_active():
        if not runtime['active']:
            raise HomeAssistantError('Planner is unloading.')

    # A legacy proposal can be bound only by the original YAML import.
    if (entry.source == config_entries.SOURCE_IMPORT
            and state.get('status') in ('pending', 'applying', 'needs_review')
            and not state.get('source_entry_id')):
        state['source_entry_id'] = entry.entry_id
        await store.async_save(state)

    async def request(method, url, *, body=None, grocy=False, llm_timeout=DEFAULT_LLM_TIMEOUT):
        # Do not limit socket-read time separately: nonstreaming inference can be queued.
        # A bounded total deadline includes connection-pool waiting and full response.
        timeout = (aiohttp.ClientTimeout(total=30) if grocy else
                   aiohttp.ClientTimeout(total=llm_timeout, sock_connect=60))
        try:
            async with session.request(method, url, json=body, headers=headers if grocy else None,
                                       timeout=timeout, allow_redirects=False) as response:
                if not 200 <= response.status < 300:
                    if grocy:
                        raise HomeAssistantError(f'Grocy HTTP {response.status}')
                    raw = await response.content.read(4096)
                    reason = safe_error_reason(raw.decode('utf-8', errors='replace'))
                    raise HomeAssistantError(
                        f'LLM HTTP {response.status}: {reason}. Check the LLM server logs.')
                return await response.json(content_type=None) if response.status != 204 else None
        except asyncio.TimeoutError:
            if grocy:
                raise
            # Do not automatically repeat a timed-out inference: the server may still
            # be working on it. The caller can resume the checkpoint later.
            raise HomeAssistantError(
                f'LLM request timed out (total limit {llm_timeout} seconds; '
                'TCP connection limit 60 seconds). Draft retained; '
                'check the shared server and resume generation.') from None

    async def get(path):
        return await request('GET', base+path, grocy=True)

    def publish():
        runtime['state'] = state
        async_dispatcher_send(hass, SIGNAL)

    async def save():
        await store.async_save(state)
        publish()

    def require_pending(call):
        if state.get('draft'):
            raise HomeAssistantError('Finish or discard the generation draft before reviewing a proposal.')
        if state.get('status') != 'pending' or call.data['proposal_id'] != state.get('proposal_id'):
            raise HomeAssistantError('No matching pending proposal; refresh the review.')

    async def notify(title, message):
        await hass.services.async_call('persistent_notification','create',
            {'title': title, 'message': message, 'notification_id':DOMAIN}, blocking=True)

    async def generate(call):
        """Generate a sequential or atomic full-window draft, without Grocy writes."""
        nonlocal state
        async with lock:
            require_active()
            cfg = effective_settings(entry.data, entry.options)
            llm_timeout = inference_timeout(call.data.get('llm_timeout', cfg['llm_timeout']))
            cloud = cfg['provider'] == 'ha_ai_task'
            try:
                strategy = planning_strategy(cfg['planning_strategy'], cfg['provider'])
            except ValueError as err:
                raise HomeAssistantError(str(err)) from None
            direct = strategy == 'direct'
            if direct and 'max_steps' in call.data:
                raise HomeAssistantError('Direct mode plans the full window; omit max_steps or choose Sequential.')
            if cloud and call.data.get('allow_ranked_fallback'):
                raise HomeAssistantError('Ranked fallback is not supported by AI Task mode.')
            if cloud and not hass.services.has_service('ai_task', 'generate_data'):
                raise HomeAssistantError('Home Assistant AI Task generate_data is unavailable.')
            if state.get('status') in ('applying','needs_review'):
                raise HomeAssistantError('Reconcile the interrupted apply first.')
            draft = state.get('draft')
            if draft:
                if draft.get('quality_version') != 1:
                    raise HomeAssistantError('Draft predates the revised selection safeguards. Discard it and generate again.')
                if draft['source_entry_id'] != entry.entry_id:
                    raise HomeAssistantError('Draft belongs to another configuration; discard it first.')
                if any(k in call.data for k in ('start_date','replace_proposal_id','feedback')):
                    raise HomeAssistantError('Resume without new date or feedback parameters, or discard the draft first.')
                if draft_settings(cfg) != draft['settings']:
                    raise HomeAssistantError('Planning options changed. Restore the original options or discard the draft.')
            elif state.get('status') == 'pending' and call.data.get('replace_proposal_id') != state.get('proposal_id'):
                raise HomeAssistantError('Existing proposal pending; reject or explicitly revise it.')
            stage = 'validate planning dates'
            runtime['generating'] = True
            publish()
            try:
                today = dt_util.now().date()
                if draft:
                    start = max(today, date.fromisoformat(draft['start_date']))
                    end = date.fromisoformat(draft['end_date'])
                    if start > end:
                        raise HomeAssistantError('Draft window has expired; discard and generate a new draft.')
                    if 'allow_ranked_fallback' in call.data:
                        draft['allow_ranked_fallback'] = call.data['allow_ranked_fallback']
                else:
                    start = date.fromisoformat(call.data['start_date']) if 'start_date' in call.data else today + timedelta(days=1)
                    if start < today:
                        raise HomeAssistantError('Start date is in the past')
                    end = start + timedelta(days=cfg['planning_days']-1)
                    draft = {'draft_id':uuid.uuid4().hex,'source_entry_id':entry.entry_id,
                             'start_date':str(start),'end_date':str(end),'settings':draft_settings(cfg),
                             'feedback':call.data.get('feedback',''),
                             'allow_ranked_fallback':call.data.get('allow_ranked_fallback',False),
                             'quality_version':1,
                             'entries':[],'created_at':dt_util.now().isoformat()}
                days = (end-start).days+1
                stage = 'retrieve meal sections and existing meals'
                sections, existing = await asyncio.gather(
                    get('/objects/meal_plan_sections'), get('/objects/meal_plan'))
                section_map, section_names = resolve_sections(sections, cfg['section_ids'])
                selected = {section_map[s]:s for s in WEEKEND_SECTIONS}
                weekday, weekend = cfg['weekday_sections'], cfg['weekend_sections']
                targets = ordered_targets(slots(start, days, section_map, existing, weekday, weekend), section_map)
                expected_count = len(slots(start, days, section_map, [], weekday, weekend))
                state['draft'] = draft
                draft['progress'] = progress(targets, [], None)
                await save()
                inventory = None
                entries = []
                new_steps = 0
                if targets:
                    stage = 'retrieve recipe and stock data'
                    recipes, positions, stock, products, conversions, nestings = await asyncio.gather(
                        get('/objects/recipes'), get('/objects/recipes_pos'),
                        get('/objects/stock'), get('/objects/products'),
                        get('/objects/quantity_unit_conversions'), get('/objects/recipes_nestings'))
                    stage = 'classify recipes by meal role'
                    eligible = eligible_ids(recipes, cfg['recipe_ids'], allow_unclassified=cloud)
                    stage = 'build inventory projection'
                    inventory = Inventory(recipes, positions, products, stock, conversions, nestings, today)
                    inventory.reserve_existing(existing, end)
                    history = [r for r in existing if r.get('recipe_id')]
                    if direct:
                        stage = 'build full-window AI Task payload'
                        draft['progress'] = progress(targets, [], (targets[0][0], selected[targets[0][1]]))
                        publish()
                        entity = hass.states.get(cfg['ai_task_entity'])
                        if entity is None or entity.state == 'unavailable':
                            raise HomeAssistantError('Selected AI Task entity is unavailable. Draft retained.')
                        try:
                            payload = direct_payload(cfg['ai_task_entity'], targets, selected, eligible,
                                                     inventory, cfg['servings'], cfg['preferences']+' '+draft['feedback'], history,
                                                     previous_violation=draft.get('direct_validation_error'))
                            stage = 'Direct full-window AI Task inference'
                            async with asyncio.timeout(llm_timeout):
                                reply = await hass.services.async_call('ai_task', 'generate_data', payload,
                                    blocking=True, return_response=True, context=call.context)
                            stage = 'validate complete Direct response'
                            choices = validate_direct(reply, targets, selected, eligible, history)
                        except asyncio.TimeoutError:
                            raise HomeAssistantError(f'Direct AI Task exceeded {llm_timeout} seconds. Draft retained; no automatic retry.') from None
                        except DirectAbstention as err:
                            if call.data.get('debug_model_output', False):
                                _LOGGER.warning('Direct AI Task abstained: %s; rationale: %s', str(err), repr(err.reason))
                            raise HomeAssistantError(f'{err}. Draft retained; no partial batch accepted.') from None
                        except DirectConstraintError as err:
                            draft['direct_validation_error'] = str(err)[:500]
                            await save()
                            raise HomeAssistantError(f'{err}. Draft retained; no partial batch accepted. '
                                                     'Explicitly resume to include this violation in the next request.') from None
                        except ValueError as err:
                            raise HomeAssistantError(f'{err}. Draft retained; no partial batch accepted.') from None
                        except HomeAssistantError:
                            raise HomeAssistantError('Direct AI Task request failed. Check provider logs. Draft retained; no automatic retry.') from None
                        stage = 'project cumulative inventory for Direct batch'
                        for day, sid in targets:
                            rid, reason = choices[(day, sid)]
                            projection = inventory.evaluate(rid, cfg['servings'], date.fromisoformat(day), allocate=True)
                            entries.append({'day':day,'section_id':sid,'section':section_names[sid],'role':selected[sid],
                                'recipe_id':rid,'recipe':str(inventory.recipes[rid]['name'])[:100],
                                'recipe_servings':cfg['servings'],'type':'recipe','inventory':projection,
                                'selection_source':'llm','selection_attempts':1,'inference_provider':cfg['provider'],
                                'planning_strategy':'direct','selection_reason':reason})
                        draft.pop('direct_validation_error', None)
                        draft['entries'] = entries
                        draft['progress'] = progress(targets, entries, None)
                        await save()
                    else:
                        saved = reusable_entries(draft['entries'], targets, selected, section_names,
                                                 inventory.recipes, eligible, cfg['servings'])
                        # Keep valid checkpoints, including later ones if a new gap appeared.
                        draft['entries'] = list(saved.values())
                        draft['progress'] = progress(targets, draft['entries'], None)
                        await save()
                        for day, sid in targets:
                            name = selected[sid]
                            key = (day, sid)
                            recent = recent_ids(history + entries, day)
                            if key in saved and saved[key]['recipe_id'] in recent:
                                saved.pop(key)
                                draft['entries'] = [saved[k] for k in targets if k in saved]
                            draft['progress'] = progress(targets, draft['entries'], (day, name))
                            if key in saved:
                                stage = f'replay saved selection for {day} {name}'
                                row = dict(saved[key])
                                rid = row['recipe_id']
                                row['inventory'] = inventory.evaluate(rid, cfg['servings'],
                                                                     date.fromisoformat(day), allocate=True)
                                entries.append(row)
                            else:
                                if call.data.get('max_steps') is not None and new_steps >= call.data['max_steps']:
                                    await save()
                                    return
                                publish()
                                stage = f'rank recipes for {day} {name}'
                                candidates = inventory.candidates(eligible[name], recent,
                                                                  cfg['servings'], date.fromisoformat(day),
                                                                  limit=len(inventory.recipes) if cloud else 3)
                                if not candidates:
                                    report = catalog(recipes, cfg['recipe_ids'], allow_unclassified=cloud)
                                    raise HomeAssistantError(f'No eligible non-repeating recipes for {day} {name}. '
                                        f"Provider: {cfg['provider']}; {len(eligible[name])} eligible before repeat exclusion; "
                                        f"allowlist size: {report['allowlist_counts'][name]} (None means unrestricted); "
                                        f"classification counts: {report['classification_counts']}. "
                                        'Run recipe_catalog for details. '
                                        'AI Task permits unclassified recipes; local Ollama requires classification or allowlists. '
                                        'Draft retained.')
                                reason = None
                                if cloud:
                                    stage = f'AI Task inference for {day} {name}'
                                    entity = hass.states.get(cfg['ai_task_entity'])
                                    if entity is None or entity.state == 'unavailable':
                                        raise HomeAssistantError('Selected AI Task entity is unavailable. Draft retained.')
                                    try:
                                        payload = task_payload(cfg['ai_task_entity'], name, day, cfg['servings'],
                                                               cfg['preferences']+' '+draft['feedback'], candidates)
                                        async with asyncio.timeout(llm_timeout):
                                            reply = await hass.services.async_call('ai_task', 'generate_data', payload,
                                                blocking=True, return_response=True, context=call.context)
                                        rid, reason = validate_task_response(reply, {r['id'] for r in candidates})
                                    except asyncio.TimeoutError:
                                        raise HomeAssistantError(f'AI Task exceeded {llm_timeout} seconds. Draft retained; no automatic retry.') from None
                                    except NoSuitableRecipe as err:
                                        counts = candidate_summary(candidates)
                                        if call.data.get('debug_model_output', False):
                                            _LOGGER.warning('AI Task abstained for %s %s: %s; candidate stock counts: %s',
                                                            day, name, repr(err.reason), counts)
                                        raise HomeAssistantError(
                                            f'AI Task found no suitable recipe among {len(candidates)} eligible candidates '
                                            f'(projected stock: {counts}). '
                                            'Use debug_model_output: true to log the bounded model rationale. '
                                            'Draft retained; no meal plan was written.') from None
                                    except ValueError as err:
                                        raise HomeAssistantError(f'{err}. Draft retained; no meal plan was written.') from None
                                    except HomeAssistantError:
                                        raise HomeAssistantError('AI Task request failed. Check the selected provider logs. Draft retained; no automatic retry.') from None
                                    selection_source = 'llm'
                                    attempt = 0
                                else:
                                    stage = f'build selection prompt for {day} {name}'
                                    selection = None
                                    for attempt in range(2):
                                        prompt, mapping, candidate_rows = selection_prompt(name, day, cfg['servings'],
                                            cfg['preferences']+' '+draft['feedback'], recent,
                                            candidates, retry=bool(attempt))
                                        stage = f'LLM inference for {day} {name} (attempt {attempt+1}/2)'
                                        reply = await request('POST',llm_base(cfg['llm_url'])+'/api/chat',llm_timeout=llm_timeout,body={
                                            'model':cfg['model'],'stream':False,'messages':[{'role':'user','content':prompt}]})
                                        stage = f'validate LLM selection for {day} {name} (attempt {attempt+1}/2)'
                                        message = reply.get('message') if isinstance(reply, dict) else None
                                        content = message.get('content') if isinstance(message, dict) else None
                                        selection = resolve_selection(content, mapping,
                                            allow_fallback=bool(attempt and can_fallback(draft['allow_ranked_fallback'], cfg['recipe_ids'], name)),
                                            candidate_rows=candidate_rows)
                                        if call.data.get('debug_model_output', False) and (not selection or selection[1] == 'ranked_fallback'):
                                            _LOGGER.warning('Rejected LLM selection for %s %s (attempt %d): %s; diagnostic: %s; transmitted options: %s',
                                                            day, name, attempt+1, diagnostic_preview(content),
                                                            selection_diagnostic(content, candidate_rows),
                                                            repr(candidate_rows))
                                        if selection:
                                            break
                                    if selection is None:
                                        raise HomeAssistantError(
                                            'Model did not return one valid candidate letter or exact option row after two attempts. '
                                            f'{selection_diagnostic(content, candidate_rows)}. Allowed letters: {", ".join(mapping)}. '
                                            'Ranked fallback requires explicit opt-in and a nonempty recipe allowlist for this meal. '
                                            'Draft saved; no meal plan was written.')
                                    rid, selection_source = selection
                                stage = f'allocate projected stock for {day} {name}'
                                projection = inventory.evaluate(rid, cfg['servings'], date.fromisoformat(day), allocate=True)
                                entries.append({'day':day,'section_id':sid,'section':section_names[sid],'role':name,
                                    'recipe_id':rid,'recipe':str(inventory.recipes[rid]['name'])[:100],
                                    'recipe_servings':cfg['servings'],'type':'recipe','inventory':projection,
                                    'selection_source':selection_source,'selection_attempts':attempt+1,
                                    'inference_provider':cfg['provider'], **({'selection_reason':reason} if reason else {})})
                                row = entries[-1]
                                new_steps += 1
                            saved[key] = row
                            draft['entries'] = [saved[k] for k in targets if k in saved]
                            draft['progress'] = progress(targets, draft['entries'], None)
                            await save()
                stage = 'finalize proposal'
                entries.sort(key=lambda r:(r['day'],WEEKEND_SECTIONS.index(r['role'])))
                state = {'status':'pending' if entries else 'no_changes','proposal_id':draft['draft_id'],
                         'start_date':str(start),'end_date':str(end),'planning_days':days, 'source_entry_id':entry.entry_id,
                         'policy':{'weekday_sections':list(weekday),'weekend_sections':list(weekend)},
                         'inference_provider':cfg['provider'], 'planning_strategy':strategy,
                         'eligible_count':expected_count,'occupied_count':expected_count-len(targets),
                         'selection_summary':{'llm':sum(r['selection_source']=='llm' for r in entries),
                             'ranked_fallback':sum(r['selection_source']=='ranked_fallback' for r in entries)},
                         'inventory_summary':{'covered':sum(r['inventory']['status']=='covered' for r in entries),
                             'shortfall':sum(r['inventory']['status']=='shortfall' for r in entries),
                             'unknown':sum(r['inventory']['status']=='unknown' for r in entries),
                             'warnings':list(dict.fromkeys(inventory.stock_warnings + inventory.reservation_warnings)) if inventory else []},
                         'entries':entries,'count':len(entries),'applied':[], 'created_at':draft['created_at']}
                await save()
            except HomeAssistantError as e:
                raise HomeAssistantError(f'Generation failed at {stage}: {e}') from None
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as e:
                raise HomeAssistantError(f'Proposal generation failed at {stage}: {type(e).__name__}. No meal plan was written.') from None
            finally:
                runtime['generating'] = False
                publish()
            if not entries:
                await hass.services.async_call('persistent_notification','dismiss',
                    {'notification_id':DOMAIN}, blocking=True)
                return
            summary = '\n'.join(f"- {r['day']} | {r['section']}: {r['recipe']} ({r['recipe_servings']}) — {r['inventory']['status']}" + (' [ranked fallback; AI selection failed]' if r['selection_source']=='ranked_fallback' else '') for r in entries)
            await notify('Grocy meal plan — review',
                         f"Proposal: {state['proposal_id']}\n\n{summary or 'All selected slots already occupied.'}\n\nStock projection is a snapshot, not a guarantee. Review shortages, unknown quantities and any ranked fallback selections before approval.")

    async def recipe_catalog(call):
        """Read-only inventory-independent classification report."""
        require_active()
        current = effective_settings(entry.data, entry.options)
        report = catalog(await get('/objects/recipes'), current['recipe_ids'],
                         allow_unclassified=current['provider'] == 'ha_ai_task')
        report['inference_provider'] = current['provider']
        report['planning_strategy'] = current['planning_strategy']
        report['ai_task_entity'] = current['ai_task_entity'] if current['provider'] == 'ha_ai_task' else None
        return report

    async def discard_draft(call):
        """Remove an incomplete draft without changing Grocy or a prior proposal."""
        async with lock:
            require_active()
            draft = state.get('draft')
            if not draft or draft['draft_id'] != call.data['draft_id']:
                raise HomeAssistantError('No matching generation draft.')
            state.pop('draft')
            await save()

    async def approve(call):
        async with lock:
            require_active()
            require_pending(call)
            if state.get('source_entry_id') != entry.entry_id:
                raise HomeAssistantError('Proposal belongs to an unknown or previous configuration. Reject and regenerate.')
            entries = state['entries']
            if all_fallback(entries):
                raise HomeAssistantError('Every meal is a ranked fallback. Reject this proposal and generate valid AI selections before approval.')
            if any(r['day'] < str(dt_util.now().date()) for r in entries):
                raise HomeAssistantError('Proposal contains past dates; reject and regenerate.')
            policy = state.get('policy', {})
            weekday = policy.get('weekday_sections', ('Dinner',))
            weekend = policy.get('weekend_sections', WEEKEND_SECTIONS)
            if any(r.get('role', r['section']) not in required_sections(date.fromisoformat(r['day']), weekday, weekend) for r in entries):
                raise HomeAssistantError('Proposal violates the current meal schedule; reject and regenerate.')
            existing = await get('/objects/meal_plan')
            recipes = await get('/objects/recipes')
            valid = {int(r['id']):str(r['name'])[:100] for r in recipes if r.get('type')=='normal'}
            current = effective_settings(entry.data, entry.options)
            eligible = eligible_ids(recipes, current['recipe_ids'],
                                    allow_unclassified=state.get('inference_provider') == 'ha_ai_task')
            if any(r['recipe_id'] not in eligible.get(r.get('role', r['section']), set()) for r in entries):
                raise HomeAssistantError('A proposed recipe is no longer eligible for its meal role. Reject and regenerate.')
            sections = {int(r['id']):str(r['name']) for r in await get('/objects/meal_plan_sections')}
            occupied = {(str(r['day'])[:10],int(r['section_id'])) for r in existing}
            if any((r['day'],r['section_id']) in occupied or valid.get(r['recipe_id']) != r['recipe'] or
                   sections.get(r['section_id']) != r['section'] for r in entries):
                raise HomeAssistantError('Grocy changed since proposal; reject and regenerate.')
            state['status']='applying'
            await save()
            try:
                for r in entries:
                    existing = await get('/objects/meal_plan')
                    if any(str(x['day'])[:10]==r['day'] and int(x['section_id'])==r['section_id'] for x in existing):
                        raise HomeAssistantError('Meal slot changed during apply.')
                    payload = {k:r[k] for k in ('day','section_id','recipe_id','recipe_servings','type')}
                    # Persist intent before POST. Never retry an ambiguous write automatically.
                    state['in_flight'] = payload
                    await save()
                    result = await request('POST',base+'/objects/meal_plan',body=payload,grocy=True)
                    state['applied'].append({'entry':payload,'result':result})
                    state.pop('in_flight',None)
                    await save()
            except Exception as e:
                state['status']='needs_review'
                await save()
                await notify('Grocy apply interrupted','Check Grocy against the saved proposal before continuing. No automatic retry or rollback was attempted.')
                raise HomeAssistantError('Apply interrupted; reconciliation required.') from e
            state['status']='applied'
            await save()
            await notify('Grocy meal plan applied',f"Added {len(entries)} approved meals.")

    async def reject(call):
        async with lock:
            require_active()
            require_pending(call)
            state['status']='rejected'
            await save()
            await notify('Grocy meal plan rejected','No Grocy entries were changed.')

    async def acknowledge(call):
        async with lock:
            require_active()
            if state.get('status') != 'needs_review' or call.data['proposal_id'] != state.get('proposal_id'):
                raise HomeAssistantError('No matching interrupted apply.')
            state['status']='reconciled'
            await save()

    if state.get('status') == 'applying':
        state['status']='needs_review'
        await save()
    else:
        publish()
    await hass.config_entries.async_forward_entry_setups(entry, ['sensor'])
    proposal_schema = vol.Schema({vol.Required('proposal_id'):cv.string})
    hass.services.async_register(DOMAIN,'generate',generate,schema=vol.Schema({
        vol.Optional('start_date'):cv.string,vol.Optional('replace_proposal_id'):cv.string,
        vol.Optional('feedback'):cv.string, vol.Optional('allow_ranked_fallback'):cv.boolean,
        vol.Optional('llm_timeout'):inference_timeout,
        vol.Optional('debug_model_output', default=False):cv.boolean,
        vol.Optional('max_steps'):vol.All(vol.Coerce(int),vol.Range(min=1,max=126))}))
    hass.services.async_register(DOMAIN,'recipe_catalog',recipe_catalog,
        schema=vol.Schema({}), supports_response=SupportsResponse.ONLY)
    hass.services.async_register(DOMAIN,'discard_draft',discard_draft,
        schema=vol.Schema({vol.Required('draft_id'):cv.string}))
    for name, handler in [('approve',approve),('reject',reject),('acknowledge_reconciliation',acknowledge)]:
        hass.services.async_register(DOMAIN,name,handler,schema=proposal_schema)
    return True

async def async_unload_entry(hass, entry):
    """Do not unload during generation or an apply; keep the saved proposal."""
    runtime = entry.runtime_data
    if runtime['lock'].locked():
        return False
    runtime['active'] = False
    if not await hass.config_entries.async_unload_platforms(entry, ['sensor']):
        runtime['active'] = True
        return False
    for service in SERVICES:
        hass.services.async_remove(DOMAIN, service)
    return True
