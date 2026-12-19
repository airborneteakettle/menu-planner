"""In-memory stand-ins for Tandoor and Open Food Facts. Shapes follow Tandoor 2.6.15."""
from app.tandoor import TandoorError

TYPES = [{"id": 1, "name": "Calories", "fdc_id": 1008}, {"id": 2, "name": "Proteins", "fdc_id": 1003},
         {"id": 3, "name": "Fats", "fdc_id": 1004}, {"id": 4, "name": "Carbohydrates", "fdc_id": 1005}]
G = {"id": 13, "name": "g", "base_unit": "g"}
PCS = {"id": 20, "name": "pcs", "base_unit": None}
CUP = {"id": 21, "name": "cup", "base_unit": "us_cup"}


def recipe(rid, kcal=2000, servings=4, missing=False, updated="v1"):
    def entry(pid, total):
        return {"id": pid, "total_value": total, "missing_value": missing,
                "food_values": {"9": {"value": total}}}
    return {"id": rid, "name": f"Recipe {rid}", "servings": servings, "updated_at": updated,
            "food_properties": {"1": entry(1, kcal), "2": entry(2, 100), "3": entry(3, 40), "4": entry(4, 200)}}


def plan(pid, day, created_by=3, rid=1, servings=4.0, meal=(2, "Dinner"), to=None, hour="12:00:00-05:00"):
    return {"id": pid, "from_date": f"{day}T{hour}", "to_date": f"{to or day}T{hour}", "servings": servings,
            "created_by": created_by, "title": "", "recipe_name": f"Recipe {rid}",
            "recipe": {"id": rid, "name": f"Recipe {rid}", "updated_at": "v1"},
            "meal_type": {"id": meal[0], "name": meal[1], "created_by": created_by}}


def food(fid=5, amount=100.0, unit=G, kcal=166.0):
    values = (kcal, 32.0, 3.0, 0.0)
    return {"id": fid, "name": "Chicken Breast", "properties_food_amount": amount, "properties_food_unit": unit,
            "properties": [{"property_type": t, "property_amount": v} for t, v in zip(TYPES, values)]}


class FakeTandoor:
    def __init__(self):
        self.plans, self.recipes, self.foods, self.conversions = [], {1: recipe(1)}, {5: food()}, []
        self.user, self.down, self.calls = 3, False, []

    def user_id(self):
        return self.user

    def get(self, path, **params):
        self.calls.append((path, params))
        if self.down:
            raise TandoorError("Tandoor is unreachable (Timeout)")
        parts = path.strip("/").split("/")
        if path == "/api/recipe/":
            return {"results": list(self.recipes.values())}
        if parts[1] == "recipe":
            if int(parts[2]) not in self.recipes:
                raise TandoorError("HTTP 404", 404)
            return self.recipes[int(parts[2])]
        if path == "/api/food/":
            return {"results": list(self.foods.values())}
        if parts[1] == "food":
            return self.foods[int(parts[2])]
        raise AssertionError(path)

    def all(self, path, **params):
        self.calls.append((path, params))
        if self.down:
            raise TandoorError("Tandoor is unreachable (Timeout)")
        plans = self.plans
        if params and params.get("to_date"):  # as Tandoor does: an entry must also END by then
            plans = [p for p in plans if (p.get("to_date") or p["from_date"])[:10] <= params["to_date"]]
        return {"/api/meal-plan/": plans, "/api/property-type/": TYPES,
                "/api/unit-conversion/": self.conversions,
                "/api/meal-type/": [{"id": 2, "name": "Dinner"}]}[path]


class Reply:
    def __init__(self, status, payload):
        self.status_code, self.payload = status, payload

    def json(self):
        return self.payload
