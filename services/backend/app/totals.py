"""The one place that adds up food. Daily and weekly views both use it."""
from app.models import MACROS


def is_counted(row, user):
    if row.status == "skipped":
        return False
    if row.source == "tandoor_shared":
        return user.count_shared_meals if row.counted is None else row.counted
    return True


def servings_of(row):
    return row.planned_servings if row.eaten_servings is None else row.eaten_servings


def totals(rows, user):
    out = dict.fromkeys(MACROS, 0.0)
    for row in rows:
        if is_counted(row, user):
            for m in MACROS:
                out[m] += (getattr(row, m) or 0) * servings_of(row)
    return {m: round(v, 1) for m, v in out.items()}
