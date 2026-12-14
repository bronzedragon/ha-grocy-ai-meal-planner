import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('quality', Path(__file__).parents[1] / 'custom_components/grocy_ai_meal_planner/quality.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class TestQuality(unittest.TestCase):
    def test_rolling_repeat_window(self):
        entries = [{'day':'2026-12-15','recipe_id':1},
                   {'day':'2026-12-16','recipe_id':2},
                   {'day':'2026-12-22','recipe_id':3},
                   {'day':'2026-12-23','recipe_id':4}]
        self.assertEqual(m.recent_ids(entries, '2026-12-22'), {2,3})
        self.assertEqual(m.recent_ids(entries, '2026-12-15'), {1})

    def test_explicit_role_fallback(self):
        self.assertFalse(m.can_fallback(False, {'Dinner':[1]}, 'Dinner'))
        self.assertFalse(m.can_fallback(True, {}, 'Dinner'))
        self.assertFalse(m.can_fallback(True, {'Dinner':[]}, 'Dinner'))
        self.assertFalse(m.can_fallback(True, {'Dinner':[1]}, 'Breakfast'))
        self.assertTrue(m.can_fallback(True, {'Dinner':[1]}, 'Dinner'))

    def test_all_fallback_guard(self):
        fallback = {'selection_source':'ranked_fallback'}
        self.assertTrue(m.all_fallback([fallback]*22))
        self.assertFalse(m.all_fallback([fallback, {'selection_source':'llm'}]))
        self.assertFalse(m.all_fallback([]))
