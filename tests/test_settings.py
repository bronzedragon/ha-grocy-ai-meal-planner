import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('settings', Path(__file__).parents[1] / 'custom_components/grocy_ai_meal_planner/settings.py')
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)


class TestSettings(unittest.TestCase):
    def setUp(self):
        self.names = {1: 'Morning', 2: 'Midday', 3: 'Evening'}
        self.values = {'model': 'local:1', 'breakfast_section': '1', 'lunch_section': '2',
                       'dinner_section': '3', 'servings': 3, 'planning_days': 21,
                       'weekday_sections': ['Dinner'], 'weekend_sections': list(s.ROLES)}

    def test_urls(self):
        self.assertEqual(s.grocy_base('http://grocy/api/'), 'http://grocy/api')
        self.assertEqual(s.grocy_base('http://grocy'), 'http://grocy/api')
        self.assertEqual(s.llm_base('http://hailo:8000/api/'), 'http://hailo:8000')
        for bad in ['file:///tmp/x', 'http://user:pass@host', 'http://host?secret=1']:
            with self.assertRaises(ValueError):
                s.clean_url(bad)

    def test_model_discovery(self):
        self.assertEqual(s.model_names({'models': [{'name': 'b'}, {'model': 'a'}, 'a']}), ['a', 'b'])
        with self.assertRaises(ValueError):
            s.model_names({'wrong': []})

    def test_policy(self):
        result = s.normalize_policy(self.values, self.names, ['local:1'])
        self.assertEqual(result['section_ids'], {'Breakfast': 1, 'Lunch': 2, 'Dinner': 3})
        self.assertEqual(result['planning_days'], 21)
        for changes in [{'dinner_section': '1'}, {'dinner_section': '99'}, {'model': 'unknown'},
                        {'weekday_sections': [], 'weekend_sections': []}, {'planning_days': 43},
                        {'recipe_ids_json': '{"Breakfast": [true]}'}]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                s.normalize_policy({**self.values, **changes}, self.names, ['local:1'])

    def test_options_override(self):
        cfg = s.effective_settings({'model': 'local:1', 'servings': 2}, {'servings': 4})
        self.assertEqual(cfg['model'], 'local:1')
        self.assertEqual(cfg['servings'], 4)
        self.assertEqual(cfg['planning_days'], 21)

    def test_inference_timeout_default_override_and_limits(self):
        self.assertEqual(s.effective_settings({}, {})['llm_timeout'], 300)
        self.assertEqual(s.effective_settings({'llm_timeout': 120}, {'llm_timeout': 600})['llm_timeout'], 600)
        self.assertEqual(s.normalize_policy(self.values, self.names, ['local:1'])['llm_timeout'], 300)
        self.assertEqual(s.normalize_policy({**self.values, 'llm_timeout': 600}, self.names, ['local:1'])['llm_timeout'], 600)
        for value in (60, 300, 900, '600'):
            self.assertEqual(s.inference_timeout(value), int(value))
        for value in (0, 59, 901, 1800, 7200, 60.5, True, None, float('inf'), 'invalid'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                s.inference_timeout(value)

    def test_legacy_timeout_settings(self):
        for value in (1800, 7200, 59, None, 'invalid'):
            with self.subTest(value=value):
                self.assertEqual(s.effective_settings({'llm_timeout': value}, {})['llm_timeout'], 300)
                self.assertEqual(s.effective_settings({'llm_timeout': 120}, {'llm_timeout': value})['llm_timeout'], 300)
        self.assertEqual(s.effective_settings({'llm_timeout': 900}, {})['llm_timeout'], 900)
        self.assertEqual(s.effective_settings({'llm_timeout': 1800}, {'llm_timeout': 600})['llm_timeout'], 600)

    def test_provider_selection(self):
        self.assertEqual(s.effective_settings({}, {})['provider'], 'ollama')
        current = s.effective_settings({'llm_url': 'http://hailo:8000'}, {})
        cfg = s.normalize_provider({'provider': 'ha_ai_task', 'ai_task_entity': 'ai_task.openai_ai_task'}, current)
        self.assertEqual(cfg['llm_url'], 'http://hailo:8000')
        self.assertEqual(cfg['ai_task_entity'], 'ai_task.openai_ai_task')
        for value in ('', 'conversation.openai', 'ai_task.foo/bar'):
            with self.assertRaises(ValueError):
                s.normalize_provider({'provider':'ha_ai_task', 'ai_task_entity':value}, current)
        self.assertEqual(s.normalize_provider({'provider':'ollama'}, cfg)['llm_url'], 'http://hailo:8000')

    def test_planning_strategy(self):
        self.assertEqual(s.effective_settings({}, {})['planning_strategy'], 'sequential')
        values = {**self.values, 'planning_strategy':'direct', 'provider':'ha_ai_task'}
        self.assertEqual(s.normalize_policy(values, self.names, ['local:1'])['planning_strategy'], 'direct')
        with self.assertRaises(ValueError):
            s.normalize_policy({**values, 'provider':'ollama'}, self.names, ['local:1'])
