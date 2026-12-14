import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('classification', Path(__file__).parents[1] / 'custom_components/grocy_ai_meal_planner/classification.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def recipe(rid, name, tags=None, kind='normal'):
    return {'id': rid, 'name': name, 'type': kind, 'userfields': {'meal_roles': tags}}


class TestClassification(unittest.TestCase):
    def setUp(self):
        self.recipes = [
            recipe(1, 'Wonton Wrappers [Homemade]', 'Ingredient'),
            recipe(2, 'Cheesecake [Instant Pot]', 'Dessert'),
            recipe(3, 'Brown Sugar Baked Oatmeal', 'Breakfast'),
            recipe(4, 'Pizza [Frozen]', 'Lunch, Dinner'),
            recipe(5, 'Chicken and rice', ['Dinner']),
            recipe(6, 'Unknown'),
            recipe(7, 'Invalid', 'Diner'),
            recipe(8, 'Conflicting', 'Dinner, Dessert'),
            recipe(9, 'Not normal', 'Dinner', 'meal-plan'),
        ]

    def test_explicit_classification(self):
        self.assertEqual(m.eligible_ids(self.recipes, {}), {
            'Breakfast': {3}, 'Lunch': {4}, 'Dinner': {4, 5}})
        self.assertEqual(m.classify(self.recipes[6])[1], 'invalid')
        self.assertEqual(m.classify(self.recipes[7])[1], 'conflicting')
        self.assertEqual(m.classify(self.recipes[8])[1], 'non_recipe')
        self.assertEqual(m.classify(recipe(10, 'Meal', ' lunch ; DINNER ')), ({'Lunch','Dinner'}, 'classified'))

    def test_allowlist_restricts_and_can_classify_untagged(self):
        result = m.eligible_ids(self.recipes, {'Breakfast': [], 'Dinner': [1,2,3,5,6,7,8,9]})
        self.assertEqual(result, {'Breakfast':set(), 'Lunch':{4}, 'Dinner':{5,6}})
        self.assertEqual(m.eligible_ids([{'id': 10, 'name': 'Stew', 'type': 'normal'}], {})['Dinner'], set())

    def test_catalog(self):
        report = m.catalog(self.recipes, {})
        self.assertEqual(report['counts'], {'Breakfast':1,'Lunch':1,'Dinner':2})
        self.assertEqual(report['unclassified_count'], 1)
        self.assertEqual(next(row for row in report['recipes'] if row['id']==2)['eligible_roles'], [])

    def test_ai_task_can_consider_untagged_but_not_excluded(self):
        result = m.eligible_ids(self.recipes, {}, allow_unclassified=True)
        self.assertEqual(result, {'Breakfast': {3,6}, 'Lunch': {4,6}, 'Dinner': {4,5,6}})
        result = m.eligible_ids(self.recipes, {'Dinner': [5]}, allow_unclassified=True)
        self.assertEqual(result['Dinner'], {5})

    def test_empty_userfields_compatible_with_ai_task(self):
        for fields in ([], {}, None):
            row = {'id': 10, 'name': 'Chicken and Rice', 'type': 'normal', 'userfields': fields}
            self.assertEqual(m.classify(row), (set(), 'unclassified'))
            self.assertEqual(m.eligible_ids([row], {}, allow_unclassified=True)['Dinner'], {10})
            self.assertEqual(m.eligible_ids([row], {})['Dinner'], set())
            self.assertEqual(m.eligible_ids([row], {'Dinner': []}, allow_unclassified=True)['Dinner'], set())
        row['userfields'] = ['invalid']
        self.assertEqual(m.classify(row)[1], 'invalid')
        self.assertEqual(m.eligible_ids([row], {}, allow_unclassified=True)['Dinner'], set())

    def test_catalog_diagnostics(self):
        report = m.catalog(self.recipes, {'Dinner': []}, allow_unclassified=True)
        self.assertEqual(report['allowlist_counts'], {'Breakfast': None, 'Lunch': None, 'Dinner': 0})
        self.assertEqual(report['classification_counts']['unclassified'], 1)
        self.assertEqual(report['counts']['Dinner'], 0)
