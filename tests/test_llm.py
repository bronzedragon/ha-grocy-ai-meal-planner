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
        for retry in (False, True):
            prompt, mapping = m.selection_prompt('Dinner', '2026-12-14', 3,
                'Vegetarian\n' * 1000, {1}, items, retry=retry)
            self.assertNotIn('\n', prompt)
            self.assertNotIn('\r', prompt)
            self.assertNotIn('\\n', prompt)
            self.assertLessEqual(len(prompt.encode('utf-8')), 1400)
            self.assertTrue(mapping)
            self.assertEqual(list(mapping.values()), list(range(1, len(mapping)+1)))
            self.assertLessEqual(len(mapping), 8)
            self.assertIn('Vegetarian', prompt)

    def test_valid_letters(self):
        mapping = {'A': 19, 'B': 1, 'C': 104}
        for reply in ('B', 'b', '"B"', '["B"]', 'B\n["B"]'):
            with self.subTest(reply=reply):
                self.assertEqual(m.resolve_selection(reply, mapping), (1, 'llm'))

    def test_echoed_list_and_invalid_choices(self):
        mapping = dict(zip('ABCDEFGH', [19,1,26,76,87,95,101,104]))
        for reply in ('[1, 19, 26, 76, 87, 95, 101, 104]', 'A B', '["A","B"]',
                      'A\n["B"]', 'Z', '19', 'choose A', '', None):
            with self.subTest(reply=reply):
                self.assertIsNone(m.resolve_selection(reply, mapping))
                self.assertEqual(m.resolve_selection(reply, mapping, True), (19, 'ranked_fallback'))
        self.assertEqual(m.resolve_selection('B', mapping, True), (1, 'llm'))

    def test_missing_letter_and_no_candidates(self):
        self.assertIsNone(m.resolve_selection('H', {'A': 42}))
        with self.assertRaises(ValueError):
            m.resolve_selection('A', {}, True)
        with self.assertRaises(ValueError):
            m.selection_prompt('Dinner', '2026-12-14', 3, '', set(), [])

    def test_error_classification(self):
        self.assertEqual(m.safe_error_reason('prompt exceeds context length'), 'possible context/token limit')
        self.assertEqual(m.safe_error_reason('failed to load model'), 'possible model loading error')
        self.assertNotIn('secret', m.safe_error_reason('secret private request content'))

    def test_selection_diagnostic(self):
        self.assertIn("A, B", m.selection_diagnostic("A, B"))
        self.assertIn("text omitted", m.selection_diagnostic("private recipe name"))
        self.assertIn("Empty", m.selection_diagnostic(" "))

    def test_opt_in_diagnostic_preview(self):
        self.assertEqual(m.diagnostic_preview('A\nB'), "'A\\nB'")
        self.assertIn('truncated', m.diagnostic_preview('X'*300))
        self.assertNotIn('X'*257, m.diagnostic_preview('X'*300))
        self.assertEqual(m.diagnostic_preview(None), '<missing string message.content>')
