# Menu Planner

A food log for a household that plans meals in [Tandoor](https://tandoor.dev). Tandoor is the food
database (recipes, foods, nutrition). Menu Planner reads it and never writes to it. The only other
food source is Open Food Facts, for barcodes. Sign-in is Authelia forward auth.

| Path | What it is |
|---|---|
| `services/backend/` | Flask + Gunicorn + SQLite: food log, goals, weight, meal plan sync, barcodes |
| `web/dashboard/` | Phone-first static page, served by nginx, which proxies `/api/` |
| `deploy/` | Compose file, env examples, Caddy and Authelia snippets |
| `docs/MIGRATION.md` | Moving from the old app, and rollback |
| `migrations/`, `scripts/` | From the old app. Unused by the new one. |

## Run locally

```bash
cd deploy
cp env/backend.env.example env/backend.env      # fill in SECRET_KEY and TOKEN_ENCRYPTION_KEY
printf 'PROXY_SOURCE_IP=all\nDASHBOARD_BIND=127.0.0.1\n' > env/compose.env
docker compose -f compose.yaml -f compose.dev.yaml --env-file env/compose.env up --build
# http://127.0.0.1:8081  -> Settings -> paste a read-scope Tandoor token
```

## Tests

```bash
cd services/backend
python3 -m venv /tmp/mp-venv && /tmp/mp-venv/bin/pip install -r requirements.txt pytest
/tmp/mp-venv/bin/python -m pytest -q
```

## Commands

```bash
docker compose exec backend flask tandoor-sync [--user NAME]
docker compose exec backend flask link-user OLD_NAME AUTHELIA_NAME
```

## How counting works

- A meal plan entry counts as **1 serving per person**. Tandoor's servings (how much is cooked) is only shown.
- A multi-day entry counts once, on its first day.
- Meals others share with you are listed but not counted, unless you count them.
- A recipe with any ingredient lacking calories, protein, carbs or fat shows as "missing nutrition".
- Past days are frozen: later changes in Tandoor do not rewrite them.
