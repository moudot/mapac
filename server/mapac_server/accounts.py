"""Appairage des appareils, comptes (super admin / admin / utilisateur), sessions, limitation des tentatives."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

from . import security as sec
from .store import Store

ROLES = ("superadmin", "admin", "user")
PAIR_MAX_PER_IP, PAIR_MAX_GLOBAL, PAIR_WINDOW = 5, 20, 3600
LOGIN_MAX_PER_USER, LOGIN_MAX_PER_IP, LOGIN_WINDOW = 5, 20, 900


class AccessError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass
class User:
    id: int
    username: str
    role: str
    disabled: bool
    must_change: bool

    def public(self) -> dict:
        return {"id": self.id, "username": self.username, "role": self.role,
                "disabled": self.disabled, "must_change_password": self.must_change}


def _user(row) -> User:
    return User(row["id"], row["username"], row["role"], bool(row["disabled"]), bool(row["must_change"]))


class Accounts:
    def __init__(self, store: Store, session_days: int = 30, clock=time.time):
        self.db = store
        self.session_ttl = session_days * 86400
        self.clock = clock

    # ---------- initialisation (mapac-admin) ----------
    def initialized(self) -> bool:
        return self.db.get("pairing_token_hash") is not None

    def init(self, superadmin: str = "superadmin") -> tuple[str, str, str]:
        if self.initialized():
            raise AccessError(409, "Serveur déjà initialisé")
        token = self.rotate_pairing_token()
        pw = sec.random_password()
        self.db.x("INSERT INTO users(username,pw_hash,role,disabled,must_change,created_at) VALUES(?,?,?,?,?,?)",
                  (superadmin, sec.hash_password(pw), "superadmin", 0, 1, self.clock()))
        return token, superadmin, pw

    def rotate_pairing_token(self) -> str:
        token = sec.new_token(32)
        self.db.put("pairing_token_hash", sec.token_hash(token))
        self.db.x("UPDATE devices SET revoked=1")
        self.db.x("UPDATE sessions SET revoked=1")
        return token

    def reset_superadmin(self) -> tuple[str, str]:
        row = self.db.one("SELECT * FROM users WHERE role='superadmin'")
        if row is None:
            raise AccessError(404, "Pas de super admin (lance mapac-admin init)")
        pw = sec.random_password()
        self.db.x("UPDATE users SET pw_hash=?, must_change=1, disabled=0 WHERE id=?", (sec.hash_password(pw), row["id"]))
        self.db.x("UPDATE sessions SET revoked=1 WHERE user_id=?", (row["id"],))
        self.db.clear_failures("login", row["username"].lower())
        return row["username"], pw

    # ---------- appairage ----------
    def pair(self, token: str, name: str, ip: str) -> tuple[str, str]:
        now = self.clock()
        if (self.db.count_failures("pair", ip, PAIR_WINDOW, now) >= PAIR_MAX_PER_IP
                or self.db.count_failures("pair", "*", PAIR_WINDOW, now) >= PAIR_MAX_GLOBAL):
            raise AccessError(429, "Trop de tentatives d'appairage. Réessaie plus tard.")
        expected = self.db.get("pairing_token_hash")
        if not expected or not sec.same(sec.token_hash(token or ""), expected):
            self.db.add_failure("pair", ip, now)
            self.db.add_failure("pair", "*", now)
            raise AccessError(403, "Jeton d'appairage invalide.")
        device_id = sec.new_token(16)
        secret = sec.new_token(32)
        name = (name or "Appareil").strip()[:60] or "Appareil"
        self.db.x("INSERT INTO devices(id,secret_hash,name,created_at,last_seen,revoked) VALUES(?,?,?,?,?,0)",
                  (device_id, sec.token_hash(secret), name, now, now))
        return device_id, secret

    def check_device(self, device_id: str, secret: str) -> bool:
        if not device_id or not secret:
            return False
        row = self.db.one("SELECT * FROM devices WHERE id=?", (device_id,))
        if row is None or row["revoked"]:
            sec.same(sec.token_hash(secret), sec.token_hash("x"))  # temps comparable
            return False
        if not sec.same(sec.token_hash(secret), row["secret_hash"]):
            return False
        now = self.clock()
        if not row["last_seen"] or now - row["last_seen"] > 300:
            self.db.x("UPDATE devices SET last_seen=? WHERE id=?", (now, device_id))
        return True

    def devices(self) -> list[dict]:
        return [{"id": r["id"], "name": r["name"], "created_at": r["created_at"], "last_seen": r["last_seen"],
                 "revoked": bool(r["revoked"])} for r in self.db.q("SELECT * FROM devices ORDER BY created_at")]

    def revoke_device(self, device_id: str) -> None:
        if not self.db.x("UPDATE devices SET revoked=1 WHERE id=?", (device_id,)):
            raise AccessError(404, "Appareil inconnu")
        self.db.x("UPDATE sessions SET revoked=1 WHERE device_id=?", (device_id,))

    def rename_device(self, device_id: str, name: str) -> None:
        if not self.db.x("UPDATE devices SET name=? WHERE id=?", (name.strip()[:60] or "Appareil", device_id)):
            raise AccessError(404, "Appareil inconnu")

    def delete_device(self, device_id: str) -> None:
        if not self.db.x("DELETE FROM devices WHERE id=?", (device_id,)):
            raise AccessError(404, "Appareil inconnu")

    # ---------- connexion ----------
    def login(self, device_id: str, username: str, password: str, ip: str) -> tuple[str, float, User]:
        now = self.clock()
        ukey = (username or "").strip().lower()
        if (self.db.count_failures("login", ukey, LOGIN_WINDOW, now) >= LOGIN_MAX_PER_USER
                or self.db.count_failures("login_ip", ip, LOGIN_WINDOW, now) >= LOGIN_MAX_PER_IP):
            raise AccessError(429, "Trop de tentatives. Réessaie dans 15 minutes.")
        row = self.db.one("SELECT * FROM users WHERE username=?", (ukey,))
        ok = sec.verify_password(row["pw_hash"] if row else sec.DUMMY_HASH, password or "")
        if not row or not ok or row["disabled"]:
            self.db.add_failure("login", ukey, now)
            self.db.add_failure("login_ip", ip, now)
            raise AccessError(401, "Identifiant ou mot de passe incorrect.")
        self.db.clear_failures("login", ukey)
        token = sec.new_token(32)
        expires = now + self.session_ttl
        self.db.x("INSERT INTO sessions(token_hash,user_id,device_id,created_at,expires_at,revoked) VALUES(?,?,?,?,?,0)",
                  (sec.token_hash(token), row["id"], device_id, now, expires))
        self.db.x("DELETE FROM sessions WHERE expires_at < ? OR revoked=1", (now - 86400,))
        return token, expires, _user(row)

    def session_user(self, token: str, device_id: str) -> Optional[User]:
        if not token:
            return None
        row = self.db.one(
            "SELECT u.*, s.device_id sd, s.expires_at se, s.revoked sr FROM sessions s JOIN users u ON u.id=s.user_id "
            "WHERE s.token_hash=?", (sec.token_hash(token),))
        if row is None or row["sr"] or row["se"] < self.clock() or row["disabled"] or row["sd"] != device_id:
            return None
        return _user(row)

    def logout(self, token: str) -> None:
        self.db.x("UPDATE sessions SET revoked=1 WHERE token_hash=?", (sec.token_hash(token),))

    def change_password(self, user: User, old: str, new: str, current_token: str) -> None:
        row = self.db.one("SELECT * FROM users WHERE id=?", (user.id,))
        if not sec.verify_password(row["pw_hash"], old or ""):
            raise AccessError(403, "Mot de passe actuel incorrect.")
        problems = sec.password_problems(new or "")
        if problems:
            raise AccessError(400, "Mot de passe trop faible : " + ", ".join(problems))
        if sec.verify_password(row["pw_hash"], new):
            raise AccessError(400, "Le nouveau mot de passe doit être différent.")
        self.db.x("UPDATE users SET pw_hash=?, must_change=0 WHERE id=?", (sec.hash_password(new), user.id))
        self.db.x("UPDATE sessions SET revoked=1 WHERE user_id=? AND token_hash<>?", (user.id, sec.token_hash(current_token)))

    # ---------- gestion des comptes ----------
    def users(self) -> list[dict]:
        return [_user(r).public() for r in self.db.q("SELECT * FROM users ORDER BY id")]

    @staticmethod
    def _can_manage(actor: User, target_role: str) -> bool:
        if actor.role == "superadmin":
            return target_role in ("admin", "user")
        if actor.role == "admin":
            return target_role == "user"
        return False

    def create_user(self, actor: User, username: str, password: str, role: str) -> dict:
        username = (username or "").strip().lower()
        if role not in ("admin", "user") or not self._can_manage(actor, role):
            raise AccessError(403, "Rôle non autorisé.")
        if not (3 <= len(username) <= 40) or not all(c.isalnum() or c in "._-@" for c in username):
            raise AccessError(400, "Identifiant : 3 à 40 caractères (lettres, chiffres, . _ - @).")
        problems = sec.password_problems(password or "")
        if problems:
            raise AccessError(400, "Mot de passe initial trop faible : " + ", ".join(problems))
        if self.db.one("SELECT 1 FROM users WHERE username=?", (username,)):
            raise AccessError(409, "Cet identifiant existe déjà.")
        uid = self.db.x("INSERT INTO users(username,pw_hash,role,disabled,must_change,created_at) VALUES(?,?,?,?,?,?)",
                        (username, sec.hash_password(password), role, 0, 1, self.clock()))
        return _user(self.db.one("SELECT * FROM users WHERE id=?", (uid,))).public()

    def update_user(self, actor: User, user_id: int, role: Optional[str] = None, disabled: Optional[bool] = None,
                    password: Optional[str] = None) -> dict:
        row = self.db.one("SELECT * FROM users WHERE id=?", (user_id,))
        if row is None:
            raise AccessError(404, "Compte inconnu.")
        target = _user(row)
        if target.role == "superadmin" or target.id == actor.id or not self._can_manage(actor, target.role):
            raise AccessError(403, "Tu ne peux pas modifier ce compte.")
        if role is not None:
            if role not in ("admin", "user") or not self._can_manage(actor, role):
                raise AccessError(403, "Rôle non autorisé.")
            self.db.x("UPDATE users SET role=? WHERE id=?", (role, user_id))
        if disabled is not None:
            self.db.x("UPDATE users SET disabled=? WHERE id=?", (1 if disabled else 0, user_id))
            if disabled:
                self.db.x("UPDATE sessions SET revoked=1 WHERE user_id=?", (user_id,))
        if password is not None:
            problems = sec.password_problems(password)
            if problems:
                raise AccessError(400, "Mot de passe trop faible : " + ", ".join(problems))
            self.db.x("UPDATE users SET pw_hash=?, must_change=1 WHERE id=?", (sec.hash_password(password), user_id))
            self.db.x("UPDATE sessions SET revoked=1 WHERE user_id=?", (user_id,))
            self.db.clear_failures("login", target.username.lower())
        return _user(self.db.one("SELECT * FROM users WHERE id=?", (user_id,))).public()

    def delete_user(self, actor: User, user_id: int) -> None:
        row = self.db.one("SELECT * FROM users WHERE id=?", (user_id,))
        if row is None:
            raise AccessError(404, "Compte inconnu.")
        target = _user(row)
        if target.role == "superadmin" or target.id == actor.id or not self._can_manage(actor, target.role):
            raise AccessError(403, "Tu ne peux pas supprimer ce compte.")
        self.db.x("DELETE FROM users WHERE id=?", (user_id,))
