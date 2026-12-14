import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('ai_task_provider', Path(__file__).parents[1] / 'custom_components/grocy_ai_meal_planner/ai_task_provider.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class TestAITask(unittest.TestCase):
    def test_payload(self):
        candidates = [{'id': i, 'name': f'Recipe {i}', 'stock_status': 'unknown',
                       'shortfall_products': [], 'ingredients': 2, 'covered': 0,
                       'shortfalls': 0, 'expiring': 0} for i in range(1, 10)]
        payload = m.task_payload('ai_task.openai_ai_task', 'Dinner', '2026-12-15', 4, '', candidates)
        self.assertEqual(payload['entity_id'], 'ai_task.openai_ai_task')
        self.assertIn('Recipe 9', payload['instructions'])
        self.assertEqual(payload['structure']['recipe_id']['selector']['number']['max'], 9)

    def test_structured_selection(self):
        for rid in (5, 5.0):
            self.assertEqual(m.validate_task_response({'data': {'recipe_id': rid, 'reason': 'Dinner'}}, {5,9}), (5,'Dinner'))
        for rid in (True, '5', 5.1, 0, 4, None, float('inf')):
            with self.subTest(rid=rid), self.assertRaises(ValueError):
                m.validate_task_response({'data': {'recipe_id': rid, 'reason': 'Dinner'}}, {5,9})
        for reply in (None, {'data': '5'}, {'data': {'recipe_id':5}}, {'data': {'recipe_id':5,'reason':''}}):
            with self.assertRaises(ValueError):
                m.validate_task_response(reply, {5,9})

    def test_future_plan_permits_shortages_without_overriding_preferences(self):
        candidate = {'id': 111, 'name': 'Chicken and rice', 'stock_status': 'shortfall',
                     'shortfall_products': ['Chicken'], 'ingredients': 3, 'covered': 2,
                     'shortfalls': 1, 'expiring': 0}
        payload = m.task_payload('ai_task.openai_ai_task', 'Dinner', '2026-12-16', 4,
                                 'No purchases', [candidate])
        self.assertIn('a recipe with missing ingredients or unknown stock is still eligible', payload['instructions'])
        self.assertIn('Unless household preferences explicitly prohibit purchases', payload['instructions'])
        self.assertIn('No purchases', payload['instructions'])
        self.assertEqual(m.candidate_summary([candidate]), {'covered': 0, 'shortfall': 1, 'unknown': 0})
        self.assertEqual(m.validate_task_response({'data': {'recipe_id': 111, 'reason': 'Purchase chicken'}},
                                                  {111}), (111, 'Purchase chicken'))

    def test_abstention_retains_bounded_reason_without_exposing_it_in_error(self):
        reason = 'Explicit household restriction: ' + 'x' * 1000
        with self.assertRaises(m.NoSuitableRecipe) as result:
            m.validate_task_response({'data': {'recipe_id': 0, 'reason': reason}}, {111})
        self.assertEqual(str(result.exception), 'AI Task found no suitable recipe')
        self.assertEqual(result.exception.reason, reason[:500])
