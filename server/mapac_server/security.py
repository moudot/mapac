"""Secrets : hachage des mots de passe (argon2), jetons, chiffrement des identifiants Ariston (AES-GCM)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import string

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, VerifyMismatchError

try:  # argon2-cffi >= 23.1
    from argon2.exceptions import InvalidHashError
except ImportError:  # Debian 12/13 : argon2-cffi 21.1
    from argon2.exceptions import InvalidHash as InvalidHashError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_PH = PasswordHasher()  # paramètres par défaut d'argon2-cffi (argon2id)


def hash_password(pw: str) -> str:
    return _PH.hash(pw)


def verify_password(pw_hash: str, pw: str) -> bool:
    try:
        return _PH.verify(pw_hash, pw)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


DUMMY_HASH = hash_password(secrets.token_hex(16))  # pour un temps constant si l'utilisateur n'existe pas


def new_token(nbytes: int = 32) -> str:
    """Jeton aléatoire (CSPRNG) ; 32 octets = 256 bits."""
    return secrets.token_urlsafe(nbytes)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def random_password(length: int = 20) -> str:
    alphabet = string.ascii_letters + string.digits + "-_.!@#%+="
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(length))
        if (any(c.islower() for c in pw) and any(c.isupper() for c in pw)
                and any(c.isdigit() for c in pw) and any(not c.isalnum() for c in pw)):
            return pw


def password_problems(pw: str) -> list[str]:
    out = []
    if len(pw) < 12:
        out.append("12 caractères minimum")
    classes = sum([any(c.islower() for c in pw), any(c.isupper() for c in pw),
                   any(c.isdigit() for c in pw), any(not c.isalnum() for c in pw)])
    if classes < 3:
        out.append("au moins 3 types parmi minuscules, majuscules, chiffres, symboles")
    return out


class SecretBox:
    """Chiffre/déchiffre de petits secrets avec une clé AES-256 stockée dans un fichier 0600."""

    def __init__(self, key_path: str):
        self.key_path = key_path
        if not os.path.exists(key_path):
            fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(AESGCM.generate_key(bit_length=256))
        with open(key_path, "rb") as f:
            self._aes = AESGCM(f.read())

    def seal(self, plaintext: str) -> str:
        nonce = os.urandom(12)
        return base64.b64encode(nonce + self._aes.encrypt(nonce, plaintext.encode(), b"mapac")).decode()

    def open(self, sealed: str) -> str:
        raw = base64.b64decode(sealed)
        return self._aes.decrypt(raw[:12], raw[12:], b"mapac").decode()
