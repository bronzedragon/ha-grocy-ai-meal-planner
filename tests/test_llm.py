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
            prompt, mapping, rows = m.selection_prompt('Dinner', '2026-12-14', 3,
                'Vegetarian\n' * 1000, {1}, items, retry=retry)
            self.assertNotIn('\n', prompt)
            self.assertNotIn('\r', prompt)
            self.assertNotIn('\\n', prompt)
            self.assertLessEqual(len(prompt.encode('utf-8')), 1400)
            self.assertTrue(mapping)
            self.assertEqual(list(mapping.values()), list(range(1, len(mapping)+1)))
            self.assertEqual(len(mapping), 2 if retry else 3)
            self.assertIn('Vegetarian', prompt)
            self.assertEqual(list(rows), list(mapping))
            for row in rows.values():
                self.assertIn(row, prompt)
            self.assertEqual(m.resolve_selection(rows['A'], mapping, candidate_rows=rows), (1, 'llm'))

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


    def test_qwen_exact_option_echo(self):
        candidates = [
            {'id': 42, 'name': 'Pizza [Frozen]', 'stock_status': 'shortfall',
             'shortfalls': 1, 'expiring': 0},
            {'id': 84, 'name': 'Soup', 'stock_status': 'covered',
             'shortfalls': 0, 'expiring': 1},
        ]
        for retry, response in (
            (False, 'A: Pizza [Frozen] (shortfall, missing 1, expiring 0, recent no)'),
            (True, 'A: Pizza [Frozen] (shortfall, missing 1)'),
        ):
            with self.subTest(retry=retry):
                prompt, mapping, rows = m.selection_prompt('Dinner', '2026-12-15', 4,
                    '', set(), candidates, retry=retry)
                self.assertEqual(rows['A'], response)
                self.assertEqual(m.resolve_selection(response, mapping, candidate_rows=rows), (42, 'llm'))
                self.assertEqual(m.resolve_selection('  ' + response + '\n', mapping, candidate_rows=rows), (42, 'llm'))
                self.assertEqual(m.resolve_selection(rows['B'], mapping, candidate_rows=rows), (84, 'llm'))
                for invalid in (
                    response.replace('A:', 'B:', 1),
                    response.replace('missing 1', 'missing 0'),
                    response.replace('Pizza [Frozen]', 'Fabricated recipe'),
                    response + ' | ' + rows['B'],
                    response + '\n' + rows['B'],
                    response + ' or B',
                    'I choose ' + response,
                    'H: Not a candidate',
                ):
                    self.assertIsNone(m.resolve_selection(invalid, mapping, candidate_rows=rows))
                other = m.selection_prompt('Dinner', '2026-12-15', 4, '', set(),
                                           candidates, retry=not retry)[2]
                self.assertIsNone(m.resolve_selection(response, mapping, candidate_rows=other))
                self.assertIsNone(m.resolve_selection(response, mapping))
                self.assertEqual(m.resolve_selection(response, mapping, True, candidate_rows=rows), (42, 'llm'))


    def test_small_shortlist_retry_and_diagnostics(self):
        candidates = [{'id': i, 'name': name, 'stock_status': 'unknown',
                       'shortfalls': 0, 'expiring': 0}
                      for i, name in enumerate(['Soup', 'Cheesecake [Instant Pot]',
                                                 'Rice', 'Pasta'], 1)]
        _, first, rows = m.selection_prompt('Dinner', '2026-12-16', 4, '', set(), candidates)
        _, second, retry_rows = m.selection_prompt('Dinner', '2026-12-16', 4, '', set(), candidates, retry=True)
        self.assertEqual(list(first), ['A', 'B', 'C'])
        self.assertEqual(list(second), ['A', 'B'])
        self.assertIsNone(m.resolve_selection('C', second, candidate_rows=retry_rows))
        typo = 'B: Cheesake [Instant Pot] (unknown, missing 0, expiring 0, recent no)'
        self.assertIsNone(m.resolve_selection(typo, first, candidate_rows=rows))
        self.assertIn('row differs', m.selection_diagnostic(typo, rows))
        self.assertEqual(m.resolve_selection(rows['B'], first, candidate_rows=rows), (2, 'llm'))
        refusal = "I'm sorry, but I can't choose an option for you."
        self.assertIsNone(m.resolve_selection(refusal, second, candidate_rows=retry_rows))
        self.assertEqual(m.selection_diagnostic(refusal, retry_rows), 'Model declined to choose')
        self.assertIn('not transmitted', m.selection_diagnostic('C: Rice', retry_rows))
        self.assertIsNone(m.resolve_selection(rows['A'] + ' | ' + rows['B'], first, candidate_rows=rows))
        self.assertNotIn('Cheesecake', m.selection_diagnostic(typo, rows))
