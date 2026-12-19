"""Turn Tandoor's recipe and food data into macros."""
from collections import deque

from app.models import MACROS

# Matched by USDA nutrient id first, then by name.
FDC_IDS = {"kcal": 1008, "protein_g": 1003, "fat_g": 1004, "carbs_g": 1005, "fiber_g": 1079}
NAMES = {"kcal": ("calories", "energy"), "protein_g": ("proteins", "protein"), "fat_g": ("fats", "fat"),
         "carbs_g": ("carbohydrates", "carbs"), "fiber_g": ("fiber", "fibre", "dietary fiber")}
REQUIRED = ("kcal", "protein_g", "carbs_g", "fat_g")

MASS = {"g": 1, "kg": 1000, "ounce": 28.349523125, "pound": 453.59237}
VOLUME = {"ml": 1, "l": 1000, "tsp": 4.92892159375, "tbsp": 14.78676478125, "fluid_ounce": 29.5735295625,
          "us_cup": 236.5882365, "pint": 473.176473, "quart": 946.352946, "gallon": 3785.411784,
          "imperial_fluid_ounce": 28.4130625, "imperial_tsp": 5.91938802083, "imperial_tbsp": 17.7581640625,
          "imperial_pint": 568.26125, "imperial_quart": 1136.5225, "imperial_gallon": 4546.09}


def macro_of(property_type):
    """Which macro a Tandoor PropertyType stands for, or None."""
    for macro, fdc in FDC_IDS.items():
        if property_type.get("fdc_id") == fdc:
            return macro
    name = (property_type.get("name") or "").strip().lower()
    return next((m for m, names in NAMES.items() if name in names), None)


def recipe_macros(recipe, property_types):
    """Per-serving macros from food_properties, or all None if any of the four is absent or partial.

    total_value covers the whole recipe. missing_value means some ingredient had no data, so the
    total is too low. Recipe-level `properties` are ignored: they can disagree with the foods.
    """
    ids = {str(p["id"]): macro_of(p) for p in property_types}
    values = {}
    for key, entry in (recipe.get("food_properties") or {}).items():
        macro = ids.get(str(key))
        if macro and not entry.get("missing_value") and entry.get("food_values"):
            values[macro] = entry.get("total_value")
    servings = recipe.get("servings") or 0
    if servings <= 0 or any(values.get(m) is None for m in REQUIRED):
        return dict.fromkeys(MACROS)
    return {m: values[m] / servings if values.get(m) is not None else None for m in MACROS}


def _node(unit, amount=1.0):
    """Reduce a unit to grams, millilitres, or itself (pieces, cans ...)."""
    base = unit.get("base_unit") or (unit.get("name") or "").strip().lower()
    if base in MASS:
        return "g", amount * MASS[base]
    if base in VOLUME:
        return "ml", amount * VOLUME[base]
    return f"unit:{unit.get('id')}", amount


def convert(source, target, conversions):
    """Convert (node, amount) to the target node through the food's conversions, or None."""
    edges = {}
    for c in conversions:
        a, av = _node(c["base_unit"], c["base_amount"])
        b, bv = _node(c["converted_unit"], c["converted_amount"])
        if av and bv:
            edges.setdefault(a, []).append((b, bv / av))
            edges.setdefault(b, []).append((a, av / bv))
    start, amount = source
    queue, seen = deque([(start, amount)]), {start}
    while queue:
        node, value = queue.popleft()
        if node == target:
            return value
        for nxt, ratio in edges.get(node, []):
            if nxt not in seen:
                seen.add(nxt)
                queue.append((nxt, value * ratio))
    return None


def food_values(food):
    """Macros per properties_food_amount of properties_food_unit."""
    out = dict.fromkeys(MACROS)
    for p in food.get("properties") or []:
        macro = macro_of(p["property_type"])
        if macro:
            out[macro] = p.get("property_amount")
    return out


def has_nutrition(food):
    values = food_values(food)
    return bool(food.get("properties_food_amount")) and bool(food.get("properties_food_unit")) \
        and all(values[m] is not None for m in REQUIRED)


def units_for(food, conversions):
    """Units the user can enter for this food."""
    target = _node(food["properties_food_unit"])[0]
    units = {"g": {"id": None, "name": "g"}}
    candidates = [food["properties_food_unit"]]
    candidates += [c[k] for c in conversions for k in ("base_unit", "converted_unit")]
    for unit in candidates:
        if unit["name"].lower() != "g" and convert(_node(unit), target, conversions) is not None:
            units.setdefault(unit["name"].lower(), {"id": unit["id"], "name": unit["name"]})
    if convert(("g", 1), target, conversions) is None:
        del units["g"]
    return list(units.values())


def scale_food(food, conversions, amount, unit=None):
    """Macros for `amount` of a food. `unit` is a Tandoor unit dict; None means grams."""
    if not has_nutrition(food):
        raise ValueError(f"{food['name']} has no nutrition in Tandoor")
    source = _node(unit, amount) if unit else ("g", amount)
    target, per = _node(food["properties_food_unit"], food["properties_food_amount"])
    converted = convert(source, target, conversions)
    if converted is None:
        raise ValueError(f"Tandoor has no unit conversion for {food['name']} from "
                         f"{unit['name'] if unit else 'g'}")
    return {m: v * converted / per if v is not None else None for m, v in food_values(food).items()}
