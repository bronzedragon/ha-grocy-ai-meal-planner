import importlib.util
from pathlib import Path
from datetime import date
from decimal import Decimal
import unittest

spec = importlib.util.spec_from_file_location('inventory', Path(__file__).parents[1] / 'custom_components/grocy_ai_meal_planner/inventory.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class TestInventory(unittest.TestCase):
    def build(self, **overrides):
        data = dict(
            recipes=[{'id':1,'name':'Soup','type':'normal','base_servings':2},
                     {'id':2,'name':'Side','type':'normal','base_servings':1}],
            positions=[{'recipe_id':1,'product_id':10,'amount':200,'qu_id':2},
                       {'recipe_id':2,'product_id':10,'amount':0.1,'qu_id':1}],
            products=[{'id':10,'name':'Carrots','qu_id_stock':1}],
            stock=[{'product_id':10,'amount':0.3,'best_before_date':'2026-12-15'},
                   {'product_id':10,'amount':0.5,'best_before_date':'2026-12-30'},
                   {'product_id':10,'amount':10,'best_before_date':'2026-12-12'}],
            conversions=[{'product_id':10,'from_qu_id':2,'to_qu_id':1,'factor':0.001}],
            nestings=[], today=date(2026,12,13))
        data.update(overrides)
        return m.Inventory(**data)

    def test_servings_and_reservation(self):
        inv = self.build()
        inv.reserve_existing([{'day':'2026-12-14','type':'recipe','recipe_id':1,'recipe_servings':3}], date(2026,12,30))
        result = inv.evaluate(1, 3, date(2026,12,16), allocate=True)
        self.assertEqual(result['status'], 'covered')
        self.assertEqual(result['ingredients'][0]['required'], 0.3)
        self.assertEqual(inv.evaluate(1, 3, date(2026,12,17))['ingredients'][0]['shortfall'], 0.1)

    def test_expiry_and_preview(self):
        inv = self.build()
        for _ in range(2):
            self.assertEqual(inv.evaluate(1, 6, date(2026,12,16))['ingredients'][0]['shortfall'], 0.1)
        self.assertEqual(inv.lots[10][0][1], Decimal('0.3'))

    def test_unknown_conversion(self):
        result = self.build(conversions=[]).evaluate(1, 3, date(2026,12,14))
        self.assertEqual(result['status'], 'unknown')
        self.assertTrue(result['warnings'])

    def test_nested_and_cycle(self):
        inv = self.build(nestings=[{'recipe_id':1,'includes_recipe_id':2,'servings':2}])
        self.assertEqual(inv.evaluate(1, 4, date(2026,12,14))['ingredients'][0]['required'], 0.8)
        cycle = self.build(nestings=[{'recipe_id':1,'includes_recipe_id':1,'servings':1}])
        self.assertEqual(cycle.evaluate(1, 2, date(2026,12,14))['status'], 'unknown')

    def test_conversion_precedence_and_conflict(self):
        inv = self.build(conversions=[{'product_id':0,'from_qu_id':2,'to_qu_id':1,'factor':0.002},
                                      {'product_id':10,'from_qu_id':2,'to_qu_id':1,'factor':0.001}])
        self.assertEqual(inv.factor(10, 2), Decimal('0.001'))
        self.assertEqual(inv.factor(10, 1), Decimal(1))
        inv.conversions[10,2,1].add(Decimal('0.003'))
        with self.assertRaises(ValueError):
            inv.factor(10,2)

    def test_unknown_scheduled_demand(self):
        inv = self.build()
        inv.reserve_existing([{'day':'2026-12-14','type':'product'}], date(2026,12,30))
        self.assertEqual(inv.evaluate(1, 2, date(2026,12,14))['status'], 'unknown')

    def test_allowlist_and_no_mutation(self):
        inv = self.build()
        self.assertEqual([r['id'] for r in inv.candidates([2],set(),3,date(2026,12,14))], [2])
        self.assertEqual(inv.candidates([],set(),3,date(2026,12,14)), [])
        self.assertEqual(inv.lots[10][0][1], Decimal('0.3'))

    def test_unknown_proposed_demand_affects_later_coverage(self):
        inv = self.build(conversions=[])
        inv.evaluate(1, 2, date(2026,12,14), allocate=True)
        self.assertEqual(inv.evaluate(2, 1, date(2026,12,15))['status'], 'unknown')

    def test_recent_recipe_is_excluded_before_ranking(self):
        inv = self.build()
        self.assertEqual([r['id'] for r in inv.candidates(None,{1},3,date(2026,12,14))], [2])
        self.assertEqual(inv.candidates(None,{1,2},3,date(2026,12,14)), [])

    def test_unknown_empty_requirements_rank_below_measurable_shortage(self):
        inv = self.build(stock=[], recipes=[
            {'id':1,'name':'Soup','type':'normal','base_servings':2},
            {'id':2,'name':'Empty recipe','type':'normal','base_servings':1}],
            positions=[{'recipe_id':1,'product_id':10,'amount':200,'qu_id':2}])
        choices = inv.candidates(None, set(), 3, date(2026,12,14))
        self.assertEqual([r['id'] for r in choices], [1,2])
        self.assertEqual([r['stock_status'] for r in choices], ['shortfall','unknown'])
