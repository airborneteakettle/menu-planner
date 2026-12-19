"""Read-only Tandoor 2.x client. There is deliberately no write method."""
import requests
from flask import current_app

from app import ApiError
from app.crypto import decrypt

TIMEOUT = 10


class TandoorError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class Tandoor:
    def __init__(self, base_url, token):
        self.base = base_url
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {token}"

    def get(self, path, **params):
        try:
            r = self.session.get(self.base + path, params=params, timeout=TIMEOUT, allow_redirects=False)
        except requests.RequestException as e:
            raise TandoorError(f"Tandoor is unreachable ({type(e).__name__})")
        if r.status_code != 200:
            hint = " (check your API token)" if r.status_code in (401, 403) else ""
            raise TandoorError(f"Tandoor returned HTTP {r.status_code} for {path}{hint}", r.status_code)
        try:
            return r.json()
        except ValueError:
            raise TandoorError(f"Tandoor sent a reply that is not JSON for {path}")

    def all(self, path, **params):
        """Follow pages by number; the `next` URL can carry the wrong scheme behind a proxy."""
        out = []
        for page in range(1, 51):
            data = self.get(path, page=page, page_size=100, **params)
            if isinstance(data, list):
                return data
            out += data["results"]
            if not data.get("next"):
                return out
        raise TandoorError(f"Too many pages for {path}")

    def user_id(self):
        data = self.get("/api/user-preference/")
        rows = data["results"] if isinstance(data, dict) else data
        if len(rows) != 1:
            raise TandoorError("Could not tell which Tandoor user this token belongs to")
        return rows[0]["user"]["id"]


def client_for(user):
    token = decrypt(user.tandoor_token) if user.tandoor_token else None
    if not token:
        raise ApiError("Link your Tandoor API token in Settings first", 409)
    if not current_app.config["TANDOOR_URL"]:
        raise ApiError("TANDOOR_URL is not set on the server", 500)
    return Tandoor(current_app.config["TANDOOR_URL"], token)
