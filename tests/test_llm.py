import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('llm', Path(__file__).parents[1] / 'custom_components/grocy_ai_meal_planner/llm.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class TestLLM(unittest.TestCase):
    def test_compact_prompt(self):
        items = [{'id': i, 'name': 'Soup\nwith carrots ' + 'é' * 100,
                  'stock_status': 'covered', 'shortfalls': 0, 'expiring': 1}
                 for i in range(1, 17)]
        prompt, allowed = m.selection_prompt('Dinner', '2026-12-14', 3,
                                             'Vegetarian\n' * 1000, {1}, items)
        self.assertNotIn('\n', prompt)
        self.assertNotIn('\r', prompt)
        self.assertNotIn('\\n', prompt)
        self.assertLessEqual(len(prompt.encode('utf-8')), 1400)
        self.assertTrue(allowed)
        self.assertTrue(allowed <= set(range(1, 9)))
        self.assertIn('Vegetarian', prompt)

    def test_error_classification(self):
        self.assertEqual(m.safe_error_reason('prompt exceeds context length'), 'possible context/token limit')
        self.assertEqual(m.safe_error_reason('failed to load model'), 'possible model loading error')
        self.assertNotIn('secret', m.safe_error_reason('secret private request content'))

    def test_no_candidates(self):
        with self.assertRaises(ValueError):
            m.selection_prompt('Dinner', '2026-12-14', 3, '', set(), [])


    def test_response_diagnostic(self):
        self.assertIn('outside', m.response_diagnostic('999', {42, 43}))
        self.assertIn('ambiguous', m.response_diagnostic('42\n[43]', {42, 43}))
        self.assertIn('empty', m.response_diagnostic('  ', {42}))
        self.assertIn('no string', m.response_diagnostic(None, {42}))
        self.assertNotIn('private recipe name', m.response_diagnostic('private recipe name', {42}))
        self.assertNotIn('999' * 50, m.response_diagnostic('999' * 50, {42}))
        self.assertEqual(m.retry_instruction({43, 42}), ' Choose exactly one of these IDs: 42, 43. Return only that integer.')
