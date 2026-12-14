import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('draft', Path(__file__).parents[1] / 'custom_components/grocy_ai_meal_planner/draft.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class TestDraft(unittest.TestCase):
    def test_nearest_first_and_meal_order(self):
        targets = [('2026-12-20', 2), ('2026-12-19', 1),
                   ('2026-12-18', 1), ('2026-12-19', 3), ('2026-12-19', 2)]
        self.assertEqual(m.ordered_targets(targets, {'Breakfast': 3, 'Lunch': 2, 'Dinner': 1}),
                         [('2026-12-18', 1), ('2026-12-19', 3), ('2026-12-19', 2),
                          ('2026-12-19', 1), ('2026-12-20', 2)])

    def test_resume_revalidates_checkpoint(self):
        row = {'day':'2026-12-19','section_id':1,'role':'Dinner','section':'Dinner',
               'recipe_id':42,'recipe':'Soup','recipe_servings':3}
        targets = [('2026-12-19',1)]
        args = (targets, {1:'Dinner'}, {1:'Dinner'}, {42:{'type':'normal','name':'Soup'}}, {}, 3)
        self.assertEqual(m.reusable_entries([row], *args), {targets[0]:row})
        self.assertEqual(m.reusable_entries([row], [], *args[1:]), {})
        self.assertEqual(m.reusable_entries([row], *args[:-2], {'Dinner':[99]}, 3), {})
        self.assertEqual(m.reusable_entries([row], *args[:-1], 4), {})
        self.assertEqual(m.progress(targets, [row], None)['remaining'], 0)
        self.assertEqual(m.progress(targets, [], ('2026-12-19','Dinner'))['completed'], 0)

    def test_settings_exclude_credentials(self):
        cfg = dict(model='qwen', servings=3, planning_days=21, weekday_sections=['Dinner'],
                   weekend_sections=['Dinner'], section_ids={'Dinner':1}, preferences='',
                   recipe_ids={}, grocy_api_key='secret', llm_url='http://private')
        result = m.draft_settings(cfg)
        self.assertNotIn('grocy_api_key', result)
        self.assertNotIn('llm_url', result)
        cfg['weekday_sections'].append('Lunch')
        self.assertEqual(result['weekday_sections'], ['Dinner'])

    def test_direct_snapshot_incompatible_with_sequential(self):
        cfg = dict(model='qwen', servings=3, planning_days=21, weekday_sections=['Dinner'],
                   weekend_sections=['Dinner'], section_ids={'Dinner':1}, preferences='',
                   recipe_ids={}, provider='ha_ai_task', ai_task_entity='ai_task.openai_ai_task')
        sequential = m.draft_settings(cfg)
        self.assertNotIn('planning_strategy', sequential)
        self.assertNotEqual(m.draft_settings({**cfg, 'planning_strategy':'direct'}), sequential)
        self.assertEqual(m.draft_settings({**cfg, 'planning_strategy':'sequential'}), sequential)
