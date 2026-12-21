from datetime import date, datetime, timezone

from app import db

MACROS = ("kcal", "protein_g", "carbs_g", "fat_g", "fiber_g")
SLOTS = ("breakfast", "lunch", "dinner", "snack")


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    authelia_username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(254))
    display_name = db.Column(db.String(200))
    tandoor_user_id = db.Column(db.Integer)
    tandoor_token = db.Column(db.Text)  # Fernet ciphertext
    timezone = db.Column(db.String(64), nullable=False, default="America/Chicago")
    count_shared_meals = db.Column(db.Boolean, nullable=False, default=False)
    water_unit = db.Column(db.String(2), nullable=False, default="oz")  # oz|ml, display only


class FoodLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    date = db.Column(db.Date, nullable=False)
    meal_slot = db.Column(db.String(10), nullable=False)
    meal_moved = db.Column(db.Boolean, nullable=False, default=False)  # user chose the meal; sync keeps it
    source = db.Column(db.String(16), nullable=False)  # tandoor|tandoor_shared|adhoc|barcode|legacy
    name = db.Column(db.String(200), nullable=False)
    tandoor_mealplan_id = db.Column(db.Integer)
    tandoor_recipe_id = db.Column(db.Integer)
    tandoor_servings = db.Column(db.Float)  # how much is cooked; shown, never counted
    planned_servings = db.Column(db.Float, nullable=False, default=1.0)
    eaten_servings = db.Column(db.Float)
    status = db.Column(db.String(8), nullable=False, default="planned")
    counted = db.Column(db.Boolean)  # shared rows only; NULL follows the user's setting
    kcal = db.Column(db.Float)
    protein_g = db.Column(db.Float)
    carbs_g = db.Column(db.Float)
    fat_g = db.Column(db.Float)
    fiber_g = db.Column(db.Float)
    nutrition_source = db.Column(db.String(16), nullable=False, default="missing")
    food_ref = db.Column(db.String(500))
    items = db.Column(db.JSON(none_as_null=True))  # ingredients of an entry; see routes/log.py
    orphaned = db.Column(db.Boolean, nullable=False, default=False)
    synced_at = db.Column(db.DateTime)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        db.UniqueConstraint("user_id", "tandoor_mealplan_id", "date", name="uq_log_mealplan"),
        db.Index("ix_log_user_date", "user_id", "date"),
    )

    def untouched(self):
        return (self.eaten_servings is None and self.status == "planned" and self.counted is None
                and not self.meal_moved)


class MealTypeMap(db.Model):
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), primary_key=True)
    tandoor_meal_type_id = db.Column(db.Integer, primary_key=True)
    meal_slot = db.Column(db.String(10), nullable=False)
    name = db.Column(db.String(100))


class TandoorRecipeCache(db.Model):
    recipe_id = db.Column(db.Integer, primary_key=True)
    updated_at = db.Column(db.String(40))  # Tandoor's value, compared as text
    name = db.Column(db.String(200), nullable=False)
    servings = db.Column(db.Float)
    kcal = db.Column(db.Float)
    protein_g = db.Column(db.Float)
    carbs_g = db.Column(db.Float)
    fat_g = db.Column(db.Float)
    fiber_g = db.Column(db.Float)
    fetched_at = db.Column(db.DateTime, nullable=False)


class BarcodeCache(db.Model):
    barcode = db.Column(db.String(14), primary_key=True)
    source = db.Column(db.String(8), nullable=False)  # off|manual
    found = db.Column(db.Boolean, nullable=False, default=True)
    name = db.Column(db.String(200))
    brand = db.Column(db.String(200))
    serving_g = db.Column(db.Float)
    per_100g = db.Column(db.JSON)
    per_serving = db.Column(db.JSON)
    fetched_at = db.Column(db.DateTime, nullable=False)
    expires_at = db.Column(db.DateTime)  # NULL: never (manual)


class SyncState(db.Model):
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), primary_key=True)
    last_started_at = db.Column(db.DateTime)
    last_success_at = db.Column(db.DateTime)
    last_error = db.Column(db.String(500))


class DietGoal(db.Model):
    id      = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    calories_target = db.Column(db.Float)
    protein_g_target = db.Column(db.Float)
    carbs_g_target = db.Column(db.Float)
    fat_g_target = db.Column(db.Float)
    fiber_g_target = db.Column(db.Float)  # optional
    goal_weight    = db.Column(db.Float)  # optional, unitless (user's chosen unit)
    water_ml_target = db.Column(db.Float)  # optional; stored in ml, shown in the user's unit
    created_at = db.Column(db.Date, default=date.today)
    notes = db.Column(db.Text)

    def to_dict(self):
        return {
            "id": self.id,
            "calories_target": self.calories_target,
            "protein_g_target": self.protein_g_target,
            "carbs_g_target": self.carbs_g_target,
            "fat_g_target": self.fat_g_target,
            "fiber_g_target": self.fiber_g_target,
            "goal_weight": self.goal_weight,
            "water_ml_target": self.water_ml_target,
            "created_at": self.created_at.strftime("%Y-%m-%d"),
            "notes": self.notes,
        }


class WeightEntry(db.Model):
    __tablename__ = 'weight_entry'
    id         = db.Column(db.Integer, primary_key=True)
    user_id    = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    date       = db.Column(db.Date, nullable=False)
    weight     = db.Column(db.Float, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)

    __table_args__ = (
        db.UniqueConstraint('user_id', 'date', name='uq_we_user_date'),
    )

    def to_dict(self):
        return {
            'id':     self.id,
            'date':   self.date.isoformat(),
            'weight': self.weight,
        }


class WaterEntry(db.Model):
    """One drink. Kept in ml, so a change of display unit never rounds what was logged."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    date = db.Column(db.Date, nullable=False)
    ml = db.Column(db.Float, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    __table_args__ = (db.Index("ix_water_user_date", "user_id", "date"),)

    def to_dict(self):
        return {"id": self.id, "date": self.date.isoformat(), "ml": self.ml}


class SavedFood(db.Model):
    """Recent: a food the user logged, kept when the log entry is deleted. See app/history.py."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    key = db.Column(db.String(300), nullable=False)
    name = db.Column(db.String(200), nullable=False)
    source = db.Column(db.String(8), nullable=False)  # adhoc|barcode|recipe
    items = db.Column(db.JSON(none_as_null=True))
    spec = db.Column(db.JSON(none_as_null=True))  # barcode: {"barcode", "grams"|"servings"}
    kcal = db.Column(db.Float)
    protein_g = db.Column(db.Float)
    carbs_g = db.Column(db.Float)
    fat_g = db.Column(db.Float)
    fiber_g = db.Column(db.Float)
    planned_servings = db.Column(db.Float, nullable=False, default=1.0)
    nutrition_source = db.Column(db.String(16), nullable=False, default="manual")
    food_ref = db.Column(db.String(500))
    tandoor_recipe_id = db.Column(db.Integer)
    use_count = db.Column(db.Integer, nullable=False, default=0)
    last_used_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    __table_args__ = (db.UniqueConstraint("user_id", "key", name="uq_saved_food_key"),)
