import importlib.util
from pathlib import Path
from datetime import date, timedelta
import unittest

spec = importlib.util.spec_from_file_location('planner',Path(__file__).parents[1]/'custom_components/grocy_ai_meal_planner/planner.py')
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)

class TestPlanner(unittest.TestCase):
    def test_slots(self):
        sections = {'Breakfast': 2, 'Lunch': 3, 'Dinner': 1}
        start = date(2026,12,8)
        full = p.slots(start,21,sections,[])
        self.assertEqual(len(full),33)
        self.assertEqual(sum(s == 1 for _,s in full),21)
        self.assertEqual(sum(s == 2 for _,s in full),6)
        self.assertEqual(sum(s == 3 for _,s in full),6)
        self.assertNotIn(('2026-12-08',2),full)
        self.assertNotIn(('2026-12-08',3),full)
        self.assertIn(('2026-12-12',2),full)
        self.assertIn(('2026-12-12',3),full)
        rows = [{'day':'2026-12-12','section_id':1,'type':'note'},
                {'day':'2026-12-12','section_id':1,'type':'recipe'},
                {'day':'2026-12-08','section_id':2,'type':'recipe'}]
        missing = p.slots(start,21,sections,rows)
        self.assertEqual(len(missing),32)
        self.assertNotIn(('2026-12-12',1),missing)
        self.assertIn(('2026-12-12',2),missing)
        self.assertIn(('2026-12-12',3),missing)
        existing = [{'day':d,'section_id':s} for d,s in full]
        self.assertEqual(p.slots(start,21,sections,existing),[])
        self.assertEqual(len(p.slots(date(2026,12,15),21,sections,existing)),11)

    def test_all_start_weekdays_and_year_boundary(self):
        sections = {'Breakfast': 12, 'Lunch': 13, 'Dinner': 11}
        for offset in range(7):
            start = date(2026, 12, 27) + timedelta(days=offset)
            with self.subTest(start=start):
                full = p.slots(start, p.PLANNING_DAYS, sections, [])
                self.assertEqual(len(full), 33)
                self.assertEqual(len(set(full)), 33)
                self.assertEqual(full[0][0], start.isoformat())
                self.assertEqual(full[-1][0], (start + timedelta(days=20)).isoformat())
                for day, sid in full:
                    if date.fromisoformat(day).weekday() < 5:
                        self.assertEqual(sid, 11)

    def test_existing_rows_outside_window_and_sections(self):
        sections = {'Breakfast': 2, 'Lunch': 3, 'Dinner': 1}
        start = date(2026, 12, 8)
        existing = [
            {'day': '2026-12-07', 'section_id': '1'},
            {'day': '2026-12-29', 'section_id': '1'},
            {'day': '2026-12-12', 'section_id': '4'},
            {'day': '2026-12-12 00:00:00', 'section_id': '2'},
        ]
        result = p.slots(start, 21, sections, existing)
        self.assertEqual(len(result), 32)
        self.assertNotIn(('2026-12-12', 2), result)
        self.assertIn(('2026-12-12', 3), result)
        self.assertIn(('2026-12-12', 1), result)

    def test_custom_policy(self):
        sections = {'Breakfast': 9, 'Lunch': 8, 'Dinner': 7}
        start = date(2026, 12, 14)
        self.assertEqual(p.slots(start, 7, sections, [], ('Lunch',), ('Dinner',)),
                         [(f'2026-12-{d}', 8 if d < 19 else 7) for d in range(14, 21)])
        self.assertEqual(len(p.slots(start, 7, sections, [], (), ('Dinner',))), 2)

    def test_parse(self):
        self.assertEqual(p.parse_choices('\x60\x60\x60json\n[1,2]\n\x60\x60\x60',2,{1,2}),[1,2])
        for val in ['[true,2]','[1,3]','[1]','[1,2] text','{"id":1}']:
            with self.assertRaises(ValueError):
                p.parse_choices(val,2,{1,2})

    def test_single_slot_hailo_echo(self):
        for value in ['42\n[42]', '42\r\n[42]', '42', '[42]', '42 \n [ 42 ]']:
            with self.subTest(value=value):
                self.assertEqual(p.parse_choices(value, 1, {42, 43}), [42])

    def test_single_slot_reject_ambiguous_or_unlisted(self):
        for value in ['42\n[43]', '99\n[99]', '99', 'true', '42.0',
                      '"42"', '[true]', '[42,43]', '42\n[42]\n[43]',
                      'Recipe 42\n[42]', '42\n[42] explanation', '042\n[42]']:
            with self.subTest(value=value), self.assertRaises(ValueError):
                p.parse_choices(value, 1, {42, 43})
        with self.assertRaises(ValueError):
            p.parse_choices('42\n[42]', 2, {42, 43})
        with self.assertRaises(ValueError):
            p.parse_choices('42', 2, {42, 43})

    def test_catalog(self):
        recipes=[{'id':1,'name':'Soup','type':'normal'},{'id':2,'name':'Internal','type':'mealplan-day'},{'id':3,'name':'Pasta','type':'normal'}]
        pos=[{'recipe_id':1,'product_id':10},{'recipe_id':3,'product_id':11}]
        stock=[{'product_id':10,'amount':1,'best_before_date':'2026-12-09'}]
        c=p.recipe_catalog(recipes,pos,stock,[{'id':10,'name':'Carrot'}],date(2026,12,7))
        self.assertEqual(set(c),{1,3})
        self.assertEqual(c[1]['expiring'],1)
        self.assertEqual(p.shortlist(c,None,set())[0]['id'],1)
        self.assertEqual(p.shortlist(c,None,{1})[0]['id'],3)
        self.assertEqual([r['id'] for r in p.shortlist(c,[3],set())],[3])

if __name__=='__main__': unittest.main()
