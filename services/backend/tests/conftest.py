import pytest
from cryptography.fernet import Fernet

from app import create_app, db
from app.crypto import encrypt
from app.models import User
from tests.fakes import FakeTandoor

PROXY = "10.0.0.2"
ENV = {"SECRET_KEY": "s", "TOKEN_ENCRYPTION_KEY": Fernet.generate_key().decode(), "TRUSTED_PROXY_IPS": PROXY,
       "ALLOWED_GROUP": "users,admins", "TANDOOR_URL": "http://tandoor.test", "DATABASE_URL": "sqlite://"}


@pytest.fixture
def app():
    app = create_app({"TESTING": True}, env=ENV)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()


class Client:
    def __init__(self, app, username="ann", groups="users", ip=PROXY):
        self.client, self.ip = app.test_client(), ip
        self.headers = {"Remote-User": username, "Remote-Groups": groups, "Remote-Name": username.title(),
                        "Remote-Email": f"{username}@example.test", "X-Requested-With": "menuplanner"}

    def open(self, method, url, **kw):
        kw.setdefault("headers", self.headers)
        return self.client.open(url, method=method, environ_base={"REMOTE_ADDR": self.ip}, **kw)

    def get(self, url, **kw): return self.open("GET", url, **kw)
    def post(self, url, **kw): return self.open("POST", url, **kw)
    def put(self, url, **kw): return self.open("PUT", url, **kw)
    def patch(self, url, **kw): return self.open("PATCH", url, **kw)
    def delete(self, url, **kw): return self.open("DELETE", url, **kw)


@pytest.fixture
def client(app):
    return Client(app)


@pytest.fixture
def make_user(app):
    def make(name="ann", tandoor_id=3, **kw):
        user = User(authelia_username=name, tandoor_token=encrypt(f"token-{name}"),
                    tandoor_user_id=tandoor_id, **kw)
        db.session.add(user)
        db.session.commit()
        return user
    return make


@pytest.fixture
def tandoor(monkeypatch):
    fake = FakeTandoor()
    for target in ("app.sync.client_for", "app.routes.log.client_for", "app.routes.foods.client_for",
                   "app.routes.settings.client_for"):
        monkeypatch.setattr(target, lambda user: fake)
    from app.routes import foods
    foods._cache.clear()
    return fake
