"""Native setup and options flows for the single local planner."""
import asyncio
import json
import logging

import aiohttp
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv, selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from .settings import (ROLES, DEFAULTS, grocy_base, llm_base, effective_settings,
                       section_catalog, default_mapping, model_names, normalize_policy,
                       MIN_LLM_TIMEOUT, MAX_LLM_TIMEOUT, normalize_provider)

DOMAIN = 'grocy_ai_meal_planner'
_LOGGER = logging.getLogger(__name__)


class DiscoveryError(Exception):
    """A safe translated error; never include connection credentials."""


async def discover(hass, data):
    session = async_get_clientsession(hass)

    async def get(url, headers=None, grocy=False):
        try:
            async with session.get(url, headers=headers, allow_redirects=False,
                                   timeout=aiohttp.ClientTimeout(total=20 if grocy else 60)) as response:
                if grocy and response.status in (401, 403):
                    raise DiscoveryError('invalid_auth')
                if response.status != 200:
                    raise DiscoveryError('grocy_connect' if grocy else 'llm_connect')
                return await response.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
            raise DiscoveryError('grocy_connect' if grocy else 'llm_connect') from err

    try:
        base = grocy_base(data['grocy_url'])
        llm = llm_base(data['llm_url']) if data.get('provider', 'ollama') == 'ollama' else None
    except ValueError as err:
        raise DiscoveryError('invalid_url') from err
    rows = await get(base + '/objects/meal_plan_sections',
                     {'GROCY-API-KEY': data['grocy_api_key'], 'Accept': 'application/json'}, True)
    try:
        names = section_catalog(rows)
    except (ValueError, TypeError, KeyError, AttributeError) as err:
        raise DiscoveryError('grocy_connect') from err
    if len(names) < 3:
        raise DiscoveryError('missing_sections')
    if data.get('provider') == 'ha_ai_task':
        state = hass.states.get(data['ai_task_entity'])
        if state is None or state.state == 'unavailable' or not hass.services.has_service('ai_task', 'generate_data'):
            raise DiscoveryError('ai_task_unavailable')
        return names, [data.get('model', DEFAULTS['model'])]
    response = await get(llm + '/api/tags')
    try:
        models = model_names(response)
    except (ValueError, TypeError, AttributeError) as err:
        raise DiscoveryError('llm_connect') from err
    if not models:
        raise DiscoveryError('no_models')
    return names, models


def connection_schema():
    return vol.Schema({
        vol.Required('grocy_url'): selector.TextSelector(),
        vol.Required('grocy_api_key'): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
        **provider_schema(DEFAULTS),
    })


def provider_schema(current):
    return {
        vol.Required('provider', default=current['provider']): selector.SelectSelector(
            selector.SelectSelectorConfig(options=[
                {'value': 'ollama', 'label': 'Local Ollama / Hailo-Ollama'},
                {'value': 'ha_ai_task', 'label': 'Home Assistant AI Task'}])),
        vol.Optional('llm_url', default=current['llm_url']): selector.TextSelector(),
        **({vol.Optional('ai_task_entity', default=current['ai_task_entity']):
            selector.EntitySelector(selector.EntitySelectorConfig(domain='ai_task'))}
           if current['ai_task_entity'] else
           {vol.Optional('ai_task_entity'): selector.EntitySelector(
               selector.EntitySelectorConfig(domain='ai_task'))}),
    }


def policy_schema(names, models, current):
    mapped = default_mapping(names)
    existing = current.get('section_ids', {})
    schema = {}
    if current['provider'] == 'ollama':
        schema[vol.Required('model', default=current.get('model') if current.get('model') in models else models[0])] = selector.SelectSelector(selector.SelectSelectorConfig(options=models))
    if current['provider'] == 'ha_ai_task':
        schema[vol.Required('planning_strategy', default=current.get('planning_strategy', 'sequential'))] = selector.SelectSelector(
            selector.SelectSelectorConfig(options=[
                {'value': 'sequential', 'label': 'Sequential — one meal per request'},
                {'value': 'direct', 'label': 'Direct — complete planning window'}]))
    choices = [{'value': str(i), 'label': name + ' (#' + str(i) + ')'} for i, name in names.items()]
    for role in ROLES:
        preferred = str(existing.get(role, mapped[role]))
        key = role.lower() + '_section'
        marker = vol.Required(key, default=preferred) if preferred in {o['value'] for o in choices} else vol.Required(key)
        schema[marker] = selector.SelectSelector(selector.SelectSelectorConfig(options=choices))
    schema.update({
        vol.Required('servings', default=current['servings']): vol.All(vol.Coerce(int), vol.Range(min=1, max=20)),
        vol.Required('planning_days', default=current['planning_days']): vol.All(vol.Coerce(int), vol.Range(min=1, max=42)),
        vol.Required('llm_timeout', default=current['llm_timeout']): vol.All(vol.Coerce(int), vol.Range(min=MIN_LLM_TIMEOUT, max=MAX_LLM_TIMEOUT)),
        vol.Required('weekday_sections', default=current['weekday_sections']): cv.multi_select(dict(zip(ROLES, ROLES))),
        vol.Required('weekend_sections', default=current['weekend_sections']): cv.multi_select(dict(zip(ROLES, ROLES))),
        vol.Optional('preferences', default=current['preferences']): selector.TextSelector(
            selector.TextSelectorConfig(multiline=True)),
        vol.Optional('recipe_ids_json', default=json.dumps(current['recipe_ids'])): selector.TextSelector(
            selector.TextSelectorConfig(multiline=True)),
    })
    return vol.Schema(schema)


class GrocyAIConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Configure one Grocy planner."""
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return GrocyAIOptionsFlow()

    async def async_step_user(self, user_input=None):
        if self._async_current_entries():
            return self.async_abort(reason='already_configured')
        errors = {}
        if user_input is not None:
            try:
                self.connections = {**user_input, **normalize_provider(user_input, DEFAULTS)}
                self.connections['grocy_url'] = grocy_base(user_input['grocy_url'])
                self.names, self.models = await discover(self.hass, self.connections)
            except DiscoveryError as err:
                errors['base'] = str(err)
            except (ValueError, TypeError, AttributeError):
                errors['base'] = 'invalid_provider'
            else:
                return await self.async_step_policy()
        return self.async_show_form(step_id='user', data_schema=connection_schema(), errors=errors)

    async def async_step_policy(self, user_input=None):
        if self._async_current_entries():
            return self.async_abort(reason='already_configured')
        errors = {}
        if user_input is not None:
            try:
                policy = normalize_policy({'model': self.models[0], **user_input, 'provider': self.connections['provider']}, self.names, self.models)
            except (ValueError, KeyError, TypeError):
                errors['base'] = 'invalid_policy'
            else:
                await self.async_set_unique_id(DOMAIN)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title='Grocy AI Meal Planner',
                                               data={**self.connections, **policy})
        return self.async_show_form(step_id='policy',
            data_schema=policy_schema(self.names, self.models, {**DEFAULTS, **self.connections}), errors=errors)

    async def async_step_import(self, user_input):
        if self._async_current_entries():
            return self.async_abort(reason='already_configured')
        try:
            names, models = await discover(self.hass, user_input)
            mapping = default_mapping(names)
            if not all(mapping.values()) or user_input['model'] not in models:
                raise DiscoveryError('import_failed')
            data = {**user_input, 'grocy_url': grocy_base(user_input['grocy_url']),
                    'llm_url': llm_base(user_input['llm_url']),
                    'section_ids': {role: int(i) for role, i in mapping.items()},
                    'planning_days': 21, 'weekday_sections': ['Dinner'], 'weekend_sections': list(ROLES)}
        except (DiscoveryError, ValueError, KeyError):
            _LOGGER.warning('Grocy AI Meal Planner YAML import failed; check both endpoints, sections and installed model, then restart')
            return self.async_abort(reason='import_failed')
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title='Grocy AI Meal Planner', data=data)


class GrocyAIOptionsFlow(config_entries.OptionsFlow):
    """Settings apply to future proposals without reloading or discarding state."""

    async def async_step_init(self, user_input=None):
        current = effective_settings(self.config_entry.data, self.config_entry.options)
        errors = {}
        if user_input is not None:
            try:
                self.provider = normalize_provider(user_input, current)
                self.current = {**current, **self.provider}
                self.names, self.models = await discover(self.hass, self.current)
            except DiscoveryError as err:
                errors['base'] = str(err)
            except (ValueError, TypeError, AttributeError):
                errors['base'] = 'invalid_provider'
            else:
                return await self.async_step_policy()
        return self.async_show_form(step_id='init',
            data_schema=vol.Schema(provider_schema(current)), errors=errors)

    async def async_step_policy(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                policy = normalize_policy({'model': self.models[0], **user_input, 'provider': self.current['provider']}, self.names, self.models)
            except (ValueError, TypeError, KeyError):
                errors['base'] = 'invalid_policy'
            else:
                return self.async_create_entry(title='', data={**self.provider, **policy})
        return self.async_show_form(step_id='policy',
            data_schema=policy_schema(self.names, self.models, self.current), errors=errors)
