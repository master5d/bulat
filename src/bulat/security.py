"""Пароли (scrypt) и токены (sha256) Булата: в базе лежат только хэши (D1)."""

import base64
import binascii
import hashlib
import hmac
import os
import secrets

from bulat.domain import TokenKind


_SCHEME = "scrypt"
_N, _R, _P, _DKLEN, _SALT_BYTES = 2**14, 8, 1, 32, 16
_TOKEN_PREFIX = {TokenKind.HUMAN: "bulat_h_", TokenKind.AGENT: "bulat_a_", TokenKind.WORKER: "bulat_w_", TokenKind.TABLET: "bulat_t_", TokenKind.LAB: "bulat_l_"}


def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=_N, r=_R, p=_P, dklen=_DKLEN)


def hash_password(password: str) -> str:
    salt = os.urandom(_SALT_BYTES)
    digest = _scrypt(password, salt)
    encode = lambda raw: base64.b64encode(raw).decode("ascii")
    return f"{_SCHEME}${_N}${_R}${_P}${encode(salt)}${encode(digest)}"


def verify_password(password: str, stored: str | None) -> bool:
    if stored is None:
        return False
    parts = stored.split("$")
    # Принимаем только свои параметры: чужой формат или чужая цена scrypt — отказ, а не расчёт по присланным числам.
    if len(parts) != 6 or parts[:4] != [_SCHEME, str(_N), str(_R), str(_P)]:
        return False
    try:
        salt = base64.b64decode(parts[4], validate=True)
        expected = base64.b64decode(parts[5], validate=True)
    except (binascii.Error, ValueError):
        return False
    if len(expected) != _DKLEN:
        return False
    return hmac.compare_digest(_scrypt(password, salt), expected)


# Фиктивный хэш для неизвестного логина: сверка идёт так же долго, как с настоящим (D1).
DUMMY_HASH: str = hash_password(secrets.token_urlsafe(32))


def new_token(kind: TokenKind) -> str:
    return _TOKEN_PREFIX[TokenKind(kind)] + secrets.token_urlsafe(32)


def token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def new_badge_secret() -> str:
    return secrets.token_urlsafe(32)
