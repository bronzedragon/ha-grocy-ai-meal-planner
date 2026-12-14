"""Read-only stock projection in each product's Grocy stock unit."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation


def number(value):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as err:
        raise ValueError('Invalid quantity') from err
    if not result.is_finite() or result < 0:
        raise ValueError('Invalid quantity')
    return result


def positive(value):
    result = number(value)
    if not result:
        raise ValueError('Expected positive quantity')
    return result


def flag(value):
    return str(value).lower() in ('1', 'true', 'yes')


class Inventory:
    """A snapshot; allocations never consume real stock or write to Grocy."""

    def __init__(self, recipes, positions, products, stock, conversions, nestings, today):
        self.today = today
        self.recipes = {int(r['id']): r for r in recipes}
        self.products = {int(p['id']): p for p in products}
        self.positions = defaultdict(list)
        self.nestings = defaultdict(list)
        self.conversions = defaultdict(set)
        self.lots = defaultdict(list)
        self.reservation_warnings = []
        self.stock_warnings = []
        for p in positions:
            self.positions[int(p['recipe_id'])].append(p)
        for n in nestings:
            self.nestings[int(n['recipe_id'])].append(n)
        for c in conversions:
            try:
                pid = int(c.get('product_id') or 0)
                source, target = int(c['from_qu_id']), int(c['to_qu_id'])
                factor = positive(c['factor'])
            except (ValueError, KeyError, TypeError):
                continue
            self.conversions[pid, source, target].add(factor)
            self.conversions[pid, target, source].add(Decimal(1) / factor)
        for row in stock:
            try:
                pid = int(row['product_id'])
                qty = number(row['amount'])
                expiry = date.fromisoformat(str(row['best_before_date'])[:10])
                if qty and expiry >= today and pid in self.products:
                    self.lots[pid].append([expiry, qty])
            except (ValueError, KeyError, TypeError):
                self.stock_warnings.append('Stock entry with unknown product, amount or date excluded')
        for lots in self.lots.values():
            lots.sort(key=lambda lot: lot[0])

    def factor(self, pid, unit):
        stock_unit = int(self.products[pid]['qu_id_stock'])
        unit = int(unit)
        if unit == stock_unit:
            return Decimal(1)
        # Explicit product-specific conversion takes precedence over global.
        for scope in (pid, 0):
            factors = self.conversions.get((scope, unit, stock_unit), set())
            if len(factors) == 1:
                return next(iter(factors))
            if factors:
                raise ValueError('Conflicting conversion factors')
        raise ValueError('Missing direct stock-unit conversion')

    def requirements(self, recipe_id, servings, path=()):
        """Return known fixed quantities plus reasons for incomplete calculation."""
        required = defaultdict(Decimal)
        warnings = []
        if recipe_id in path:
            return required, ['Circular nested recipe']
        try:
            recipe = self.recipes[recipe_id]
            scale = positive(servings) / positive(recipe['base_servings'])
        except (ValueError, KeyError, TypeError):
            return required, ['Recipe or base servings unavailable']
        for p in self.positions[recipe_id]:
            try:
                pid = int(p['product_id'])
                if flag(p.get('variable_amount')) or flag(p.get('only_check_single_unit_in_stock')):
                    warnings.append(f'Product {pid}: variable or single-unit-check ingredient')
                    continue
                qty = number(p['amount']) * scale * self.factor(pid, p['qu_id'])
                required[pid] += qty
                if flag(p.get('not_check_stock_fulfillment')):
                    warnings.append(f'Product {pid}: stock-check-exempt ingredient included as an estimate')
            except (ValueError, KeyError, TypeError):
                warnings.append(f"Product {p.get('product_id')}: quantity or unit unknown")
        for n in self.nestings[recipe_id]:
            try:
                nested, issues = self.requirements(int(n['includes_recipe_id']),
                    positive(n['servings']) * scale, path + (recipe_id,))
                for pid, qty in nested.items():
                    required[pid] += qty
                warnings.extend(issues)
            except (ValueError, KeyError, TypeError):
                warnings.append('Nested recipe quantity unknown')
        if not required and not warnings:
            warnings.append('No measurable recipe ingredients')
        return required, warnings

    def evaluate(self, recipe_id, servings, day, allocate=False):
        required, warnings = self.requirements(recipe_id, servings)
        details = []
        expiring = 0
        covered = 0
        for pid, qty in sorted(required.items()):
            if not qty:
                continue
            remaining = qty
            soon = False
            for lot in self.lots[pid]:
                expiry, available = lot
                if expiry < day or available <= 0:
                    continue
                take = min(available, remaining)
                if take and expiry <= day + timedelta(days=7):
                    soon = True
                remaining -= take
                if allocate:
                    lot[1] -= take
                if not remaining:
                    break
            expiring += int(soon)
            covered += int(not remaining)
            details.append({'product_id': pid, 'product': self.products[pid]['name'],
                            'stock_unit_id': int(self.products[pid]['qu_id_stock']),
                            'required': float(qty), 'allocated': float(qty-remaining),
                            'shortfall': float(remaining)})
        warnings = list(dict.fromkeys(warnings))
        short = sum(d['shortfall'] > 0 for d in details)
        uncertain = bool(warnings or self.reservation_warnings or self.stock_warnings)
        if allocate and warnings:
            self.reservation_warnings.extend(f'{day}: {w}' for w in warnings)
        status = 'shortfall' if short else ('unknown' if uncertain or not details else 'covered')
        return {'status': status, 'ingredients': details, 'covered_count': covered,
                'ingredient_count': len(details), 'shortfall_count': short,
                'expiring_count': expiring, 'warnings': warnings,
                'projection_uncertain': uncertain}

    def reserve_existing(self, entries, end):
        """Conservatively reserve all scheduled demand before proposing new meals."""
        for row in sorted(entries, key=lambda r: str(r.get('day', ''))):
            try:
                day = date.fromisoformat(str(row['day'])[:10])
                if not self.today <= day <= end:
                    continue
                kind = row.get('type')
                if kind == 'note':
                    continue
                if kind != 'recipe' or not row.get('recipe_id'):
                    self.reservation_warnings.append(f'{day}: non-recipe meal demand not modeled')
                    continue
                self.evaluate(int(row['recipe_id']), row['recipe_servings'], day, allocate=True)
            except (ValueError, KeyError, TypeError):
                self.reservation_warnings.append('Existing meal demand could not be calculated')

    def candidates(self, allowed, recent, servings, day, limit=16):
        choices = []
        for rid, recipe in self.recipes.items():
            if recipe.get('type') != 'normal' or rid in recent or (allowed is not None and rid not in allowed):
                continue
            result = self.evaluate(rid, servings, day)
            choices.append({'id': rid, 'name': str(recipe['name'])[:100],
                            'stock_status': result['status'],
                            'covered': result['covered_count'], 'ingredients': result['ingredient_count'],
                            'shortfalls': result['shortfall_count'], 'expiring': result['expiring_count'],
                            'unknown': bool(result['warnings']),
                            'shortfall_products': [d['product'][:60] for d in result['ingredients'] if d['shortfall'] > 0][:5]})
        # Unknown requirements are not evidence of sufficient stock. Prefer
        # verified coverage, then measurable shortages, then unknown coverage.
        order = {'covered': 0, 'shortfall': 1, 'unknown': 2}
        choices.sort(key=lambda r: (order[r['stock_status']], r['ingredients'] == 0, r['unknown'], r['shortfalls'],
                                    -(r['covered']/max(1,r['ingredients'])), -r['expiring'],
                                    r['id'] in recent, r['id']))
        return choices[:limit]
