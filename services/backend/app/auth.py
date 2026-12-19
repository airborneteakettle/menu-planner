"""Authelia forward auth: identity comes from Remote-* headers, only from a trusted proxy."""
import ipaddress

from flask import current_app, g, jsonify, request
from sqlalchemy.exc import IntegrityError

from app import db
from app.models import User

UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


def _trusted(addr):
    try:
        ip = ipaddress.ip_address(addr or "")
    except ValueError:
        return False
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return any(ip in net for net in current_app.config["TRUSTED_NETWORKS"])


def require_user():
    if request.path == "/healthz":
        return None
    cfg = current_app.config
    if cfg["DEV_REMOTE_USER"]:
        username, email, name = cfg["DEV_REMOTE_USER"], "", cfg["DEV_REMOTE_USER"]
    else:
        # request.remote_addr is the TCP peer. X-Forwarded-For is deliberately never read.
        if not _trusted(request.remote_addr):
            return jsonify(error="Not signed in"), 401
        username = request.headers.get("Remote-User", "").strip()
        groups = {x.strip() for x in request.headers.get("Remote-Groups", "").split(",") if x.strip()}
        if not username or ":" in username:
            return jsonify(error="Not signed in"), 401
        if not groups & cfg["ALLOWED_GROUPS"]:
            return jsonify(error="Your account is not allowed to use Menu Planner"), 401
        email = request.headers.get("Remote-Email", "").strip()
        name = request.headers.get("Remote-Name", "").strip() or username

    # CSRF: the Authelia cookie is shared by every *.charaska.com app. A custom header
    # forces a CORS preflight, which this app never answers.
    if request.method in UNSAFE and request.headers.get("X-Requested-With") != "menuplanner":
        return jsonify(error="Missing X-Requested-With header"), 403

    user = User.query.filter_by(authelia_username=username).first()
    if not user:
        user = User(authelia_username=username, email=email, display_name=name)
        db.session.add(user)
        try:
            db.session.commit()
        except IntegrityError:  # parallel first requests
            db.session.rollback()
            user = User.query.filter_by(authelia_username=username).one()
    elif (email and user.email != email) or (name and user.display_name != name):
        user.email, user.display_name = email or user.email, name or user.display_name
        db.session.commit()
    g.user = user
    return None
