import importlib.util
from pathlib import Path
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
import json
import unittest

spec = importlib.util.spec_from_file_location('direct', Path(__file__).parents[1] / 'custom_components/grocy_ai_meal_planner/direct.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class TestDirect(unittest.TestCase):
    def setUp(self):
        self.targets = [('2026-12-15', 3), ('2026-12-16', 3), ('2026-12-22', 3)]
        self.roles = {3:'Dinner'}
        self.eligible = {'Breakfast': set(), 'Lunch': set(), 'Dinner': {5,9}}
        self.response = {'data': {'slot_001':5, 'slot_001_reason':'Suitable',
                                  'slot_002':9, 'slot_002_reason':'Variety',
                                  'slot_003':5.0, 'slot_003_reason':'Seven days later'}}
        self.inventory = SimpleNamespace(
            recipes={5:{'name':'Rice'},9:{'name':'Soup'}},
            products={1:{'name':'Rice','qu_id_stock':2}},
            lots={1:[[date(2026,12,30),Decimal('3.5')]]},
            requirements=lambda rid, servings: ({1:Decimal(servings)},[]),
            stock_warnings=[], reservation_warnings=[])

    def test_payload(self):
        payload = m.build_payload('ai_task.openai_ai_task', self.targets, self.roles,
                                  self.eligible, self.inventory, 4, 'No peanuts', [])
        self.assertEqual(len(payload['structure']), 6)
        data = json.loads(payload['instructions'].split('names. ',1)[1])
        self.assertEqual(len(data['recipes']),2)
        self.assertEqual(data['recipes'][0]['required_stock_units'], [[1,'4']])
        self.assertEqual(data['remaining_stock_lots'], [[1,'2026-12-30','3.5']])
        self.assertEqual(data['preferences'],'No peanuts')

    def test_validate_full_window(self):
        result = m.validate_response(self.response,self.targets,self.roles,self.eligible,[])
        self.assertEqual([result[k][0] for k in self.targets],[5,9,5])

    def test_reject_invalid_or_partial_response(self):
        for bad in (0,True,'5',5.1,99, float('inf'),5):
            reply = {'data':{**self.response['data'],'slot_002':bad}}
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                m.validate_response(reply,self.targets,self.roles,self.eligible,[])
        for key in ('slot_001','slot_002_reason'):
            data = dict(self.response['data'])
            del data[key]
            with self.assertRaises(ValueError):
                m.validate_response({'data':data},self.targets,self.roles,self.eligible,[])
        with self.assertRaises(ValueError):
            m.validate_response({'data':{**self.response['data'],'extra':1}},self.targets,self.roles,self.eligible,[])
        with self.assertRaises(ValueError):
            m.validate_response(self.response,self.targets,self.roles,self.eligible,[{'day':'2026-12-14','recipe_id':5}])

    def test_no_eligible_role(self):
        with self.assertRaises(ValueError):
            m.build_payload('ai_task.openai_ai_task', self.targets, self.roles,
                            {**self.eligible,'Dinner':set()},self.inventory,4,'',[])

    def test_slot_specific_history_exclusions_and_pairs(self):
        history = [{'day':'2026-12-09','recipe_id':5}]
        payload = m.build_payload('ai_task.openai_ai_task', self.targets, self.roles,
                                  self.eligible, self.inventory, 4, '', history,
                                  previous_violation='Recipe ID 5 violates seven-day rule')
        data = json.loads(payload['instructions'].split('names. ',1)[1])
        self.assertEqual(data['slots'][0]['allowed_recipe_ids'], [9])
        self.assertEqual(data['slots'][1]['allowed_recipe_ids'], [5,9])
        self.assertEqual(data['slots'][0]['must_differ_from'], ['slot_002'])
        self.assertEqual(data['slots'][1]['must_differ_from'], ['slot_001','slot_003'])
        self.assertEqual(data['slots'][2]['must_differ_from'], ['slot_002'])
        self.assertEqual(data['previous_validation_error'], 'Recipe ID 5 violates seven-day rule')
        self.assertIn('HARD CONSTRAINTS', payload['instructions'])
        with self.assertRaisesRegex(m.DirectConstraintError, 'Recipe ID 5.*2026-12-15.*2026-12-09'):
            m.validate_response(self.response,self.targets,self.roles,self.eligible,history)

    def test_upcoming_existing_meal_conflict(self):
        history = [{'day':'2026-12-23','recipe_id':5}]
        payload = m.build_payload('ai_task.openai_ai_task', self.targets,self.roles,
                                  self.eligible,self.inventory,4,'',history)
        data = json.loads(payload['instructions'].split('names. ',1)[1])
        self.assertEqual(data['slots'][2]['allowed_recipe_ids'],[9])
        with self.assertRaisesRegex(m.DirectConstraintError,'2026-12-22.*2026-12-23'):
            m.validate_response(self.response,self.targets,self.roles,self.eligible,history)

    def test_repeat_across_roles_same_date(self):
        targets = [('2026-12-15',1),('2026-12-15',3)]
        roles = {1:'Breakfast',3:'Dinner'}
        eligible = {**self.eligible,'Breakfast':{5,9}}
        reply = {'data':{'slot_001':5,'slot_001_reason':'A','slot_002':5,'slot_002_reason':'B'}}
        with self.assertRaisesRegex(m.DirectConstraintError,'2026-12-15 Dinner'):
            m.validate_response(reply,targets,roles,eligible,[])

    def test_existing_meals_exhaust_candidates_before_inference(self):
        with self.assertRaisesRegex(ValueError,'No eligible non-repeating recipes'):
            m.build_payload('ai_task.openai_ai_task',self.targets,self.roles,self.eligible,
                            self.inventory,4,'',[{'day':'2026-12-14','recipe_id':5},
                                                 {'day':'2026-12-14','recipe_id':9}])
