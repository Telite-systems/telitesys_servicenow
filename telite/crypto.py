from cryptography.fernet import Fernet, InvalidToken
from flask import current_app


def _box():
    return Fernet(current_app.config["FIELD_ENCRYPTION_KEY"].encode())


def seal(value):
    return _box().encrypt(value.encode()).decode()


def unseal(value):
    try:
        return _box().decrypt(value.encode()).decode()
    except InvalidToken as exc:
        raise RuntimeError("A stored secret cannot be read with the current FIELD_ENCRYPTION_KEY") from exc
