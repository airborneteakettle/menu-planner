import ipaddress
import os

from cryptography.fernet import Fernet


class ConfigError(RuntimeError):
    pass


def load(env=None):
    """Read settings from the environment. Refuses to start on unsafe or missing values."""
    env = os.environ if env is None else env
    missing = [k for k in ("SECRET_KEY", "TOKEN_ENCRYPTION_KEY", "TRUSTED_PROXY_IPS", "ALLOWED_GROUP")
               if not env.get(k, "").strip()]
    if missing:
        raise ConfigError("Missing required settings: " + ", ".join(missing))
    try:
        Fernet(env["TOKEN_ENCRYPTION_KEY"].encode())
    except ValueError:
        raise ConfigError("TOKEN_ENCRYPTION_KEY is not a valid Fernet key")
    try:
        networks = [ipaddress.ip_network(p.strip(), strict=False)
                    for p in env["TRUSTED_PROXY_IPS"].split(",") if p.strip()]
    except ValueError as e:
        raise ConfigError(f"TRUSTED_PROXY_IPS: {e}")
    if not networks or any(n.prefixlen == 0 for n in networks):
        raise ConfigError("TRUSTED_PROXY_IPS must list specific addresses")

    dev_user = env.get("DEV_REMOTE_USER", "").strip()
    # Stricter than "not production": an unset FLASK_ENV must not open the door either.
    if dev_user and env.get("FLASK_ENV") != "development":
        raise ConfigError("DEV_REMOTE_USER is only allowed when FLASK_ENV=development")

    tandoor = env.get("TANDOOR_URL", "").rstrip("/")
    return {
        "SECRET_KEY": env["SECRET_KEY"],
        "TOKEN_ENCRYPTION_KEY": env["TOKEN_ENCRYPTION_KEY"],
        "TRUSTED_NETWORKS": networks,
        "ALLOWED_GROUPS": {g.strip() for g in env["ALLOWED_GROUP"].split(",") if g.strip()},
        "DEV_REMOTE_USER": dev_user,
        "TANDOOR_URL": tandoor,
        "TANDOOR_PUBLIC_URL": env.get("TANDOOR_PUBLIC_URL", "").rstrip("/") or tandoor,
        "OFF_USER_AGENT": env.get("OFF_USER_AGENT", "").strip() or "MenuPlanner/2.0",
        "OFF_URL": env.get("OFF_URL", "https://world.openfoodfacts.org").rstrip("/"),
        "FDC_API_KEY": env.get("FDC_API_KEY", "").strip(),
        "AUTHELIA_LOGOUT_URL": env.get("AUTHELIA_LOGOUT_URL", ""),
        "SQLALCHEMY_DATABASE_URI": env.get("DATABASE_URL", "sqlite:////data/menu_planner.db"),
        "MAX_CONTENT_LENGTH": 64 * 1024,
    }
