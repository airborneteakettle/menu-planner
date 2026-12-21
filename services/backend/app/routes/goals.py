import logging
from flask import Blueprint, g, jsonify
from app import db
from app.models import DietGoal
from app.routes import util

bp = Blueprint("goals", __name__)
log = logging.getLogger(__name__)


@bp.route("", methods=["GET"])
def get_goals():
    goals = DietGoal.query.filter_by(user_id=g.user.id)\
                          .order_by(DietGoal.id.desc()).all()
    return jsonify([g.to_dict() for g in goals])


@bp.route("/current", methods=["GET"])
def get_current_goal():
    goal = DietGoal.query.filter_by(user_id=g.user.id)\
                         .order_by(DietGoal.id.desc()).first()
    if not goal:
        return jsonify({})
    return jsonify(goal.to_dict())


@bp.route("", methods=["POST"])
def create_goal():
    data = util.body()
    fields = ("calories_target", "protein_g_target", "carbs_g_target", "fat_g_target",
              "fiber_g_target", "goal_weight", "water_ml_target")
    data = {**data, **{f: util.number(data.get(f), f, optional=True) for f in fields}}
    goal = DietGoal(
        user_id          = g.user.id,
        calories_target  = data.get("calories_target"),
        protein_g_target = data.get("protein_g_target"),
        carbs_g_target   = data.get("carbs_g_target"),
        fat_g_target     = data.get("fat_g_target"),
        fiber_g_target   = data.get("fiber_g_target"),
        goal_weight      = data.get("goal_weight"),
        water_ml_target  = data.get("water_ml_target"),
        notes            = data.get("notes"),
    )
    db.session.add(goal)
    db.session.commit()
    log.info("GOAL_CREATE: user=%s cal=%s prot=%s carbs=%s fat=%s fiber=%s",
             g.user.authelia_username, goal.calories_target, goal.protein_g_target,
             goal.carbs_g_target, goal.fat_g_target, goal.fiber_g_target)
    return jsonify(goal.to_dict()), 201
