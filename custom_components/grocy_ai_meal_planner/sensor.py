"""Registry-backed proposal status sensor."""
from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.core import callback
from . import SIGNAL


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([MealPlanSensor(entry)])


class MealPlanSensor(SensorEntity):
    _attr_name = 'Grocy AI Meal Plan'
    _attr_suggested_object_id = 'grocy_ai_meal_plan'
    _attr_icon = 'mdi:calendar-check'
    _attr_should_poll = False

    def __init__(self, entry):
        self._runtime = entry.runtime_data
        self._attr_unique_id = entry.entry_id + '_meal_plan'

    @property
    def native_value(self):
        if self._runtime['generating']:
            return 'generating'
        if self._runtime['state'].get('draft'):
            return 'generation_paused'
        return self._runtime['state']['status']

    @property
    def extra_state_attributes(self):
        state = self._runtime['state']
        attrs = {k: v for k, v in state.items()
                 if k not in ('status', 'source_entry_id', 'draft')}
        if draft := state.get('draft'):
            attrs.update(draft_id=draft['draft_id'], generation_progress=draft.get('progress', {}),
                         draft_entries=draft['entries'])
        return attrs

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL, self._updated))

    @callback
    def _updated(self):
        self.async_write_ha_state()
