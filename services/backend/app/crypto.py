from cryptography.fernet import Fernet, InvalidToken
from flask import current_app


def _fernet():
    return Fernet(current_app.config["TOKEN_ENCRYPTION_KEY"].encode())


def encrypt(text):
    return _fernet().encrypt(text.encode()).decode()


def decrypt(blob):
    """Return the plain token, or None if it cannot be read (e.g. the key changed)."""
    try:
        return _fernet().decrypt(blob.encode()).decode()
    except (InvalidToken, AttributeError):
        return None
