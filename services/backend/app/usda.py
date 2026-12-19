"""Text search in USDA FoodData Central, for foods that are not in Tandoor. Nothing is stored."""
from concurrent.futures import ThreadPoolExecutor

import requests
from flask import current_app

from app import ApiError
from app.nutrition import FDC_IDS, REQUIRED

URL = "https://api.nal.usda.gov/fdc/v1/foods/search"
GENERIC, BRANDED = ["Foundation", "SR Legacy", "Survey (FNDDS)"], ["Branded"]
ENERGY = (1008, 2048, 2047)  # some Foundation foods only carry the Atwater energies


def parse(food):
    """One result with macros per 100 g, or None if it lacks any of the main four."""
    values = {n.get("nutrientId"): n.get("value") for n in food.get("foodNutrients") or []}
    per = {m: values.get(i) for m, i in FDC_IDS.items()}
    per["kcal"] = next((values[i] for i in ENERGY if values.get(i) is not None), None)
    if any(per[m] is None for m in REQUIRED):
        return None
    units = [{"name": "g", "grams": 1}]
    size, unit = food.get("servingSize"), (food.get("servingSizeUnit") or "").lower()
    if size and unit in ("g", "grm"):
        units.append({"name": f"serving ({size:g} g)", "grams": size})
    for m in food.get("foodMeasures") or []:
        name, grams = m.get("disseminationText") or "", m.get("gramWeight")
        if name and grams and name != "Quantity not specified":
            units.append({"name": f"{name} ({grams:g} g)", "grams": grams})
    return {"fdc_id": food["fdcId"], "name": food.get("description") or "Unnamed",
            "brand": food.get("brandName") or food.get("brandOwner") or "", "per_100g": per, "units": units[:12]}


def _fetch(key, query, kinds):
    """POST, because USDA's server answers 400 to the parentheses of "Survey (FNDDS)" in a URL."""
    try:
        r = requests.post(URL, json={"query": query, "dataType": kinds, "pageSize": 12},
                          headers={"X-Api-Key": key}, timeout=15)
        return r.json()["foods"] if r.status_code == 200 else None
    except (requests.RequestException, ValueError, KeyError):
        return None


def search(query):
    key = current_app.config["FDC_API_KEY"]
    if not key:
        raise ApiError("USDA search is not set up on the server (FDC_API_KEY)", 503)
    # Two requests, or brands crowd out plain foods.
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda kinds: _fetch(key, query, kinds), (GENERIC, BRANDED)))
    if None in results:
        raise ApiError("The USDA food database did not answer. Try again or use Quick add.", 502)
    return [p for foods in results for p in map(parse, foods) if p]
