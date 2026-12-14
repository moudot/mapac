"""Client minimal et asynchrone de l'API cloud Ariston NET (celle de l'appli officielle).

Réimplémentation volontairement réduite (aucun code copié) des appels utilisés par la
bibliothèque MIT « python-ariston-api » (https://github.com/fustom/python-ariston-api, v0.19.25),
pour ne dépendre que de paquets Debian (python3-aiohttp). Les chemins et corps de requête
suivent ``ariston/const.py`` et ``ariston/ariston_api.py`` de cette bibliothèque :

- ``POST accounts/login`` {"usr","pwd"} -> {"token"} ; en-tête ``ar.authToken`` ensuite ;
- ``GET remote/plants`` ; ``GET remote/plants/{gw}/features`` ;
- ``POST remote/dataItems/{gw}/get?umsys=si`` {"useCache":false,"items":[{"id","zn"}],"features","culture"} ;
- ``POST remote/dataItems/{gw}/set?umsys=si`` {"items":[{"id","prevValue","value","zone"}],"features"} ;
- ``GET remote/reports/{gw}/consSequencesApi8?usages=Ch%2CDhw`` -> [{"k","p","v":[...]}].

Politique réseau (budget) :
- une requête à la fois, au moins 1 s d'écart ;
- HTTP 405 = jeton expiré -> une seule reconnexion puis on rejoue la requête une fois ;
- HTTP 429 -> disjoncteur : on respecte « Requests are blocked for N seconds » (ou Retry-After),
  sinon attente croissante 60 s, 120 s… plafonnée à 30 min ; aucune requête pendant le blocage ;
- aucune nouvelle tentative automatique pour les autres erreurs (c'est l'appelant qui décide).
Ni le mot de passe ni le jeton ne sont jamais journalisés.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any, Callable, Optional

import aiohttp

LOG = logging.getLogger("mapac.ariston")

DEFAULT_API_URL = "https://www.ariston-net.remotethermo.com/api/v2/"
DEFAULT_USER_AGENT = "RestSharp/106.11.7.0"  # celui de la bibliothèque de référence
_BLOCKED_RE = re.compile(r"blocked for (\d+) seconds", re.IGNORECASE)
COOLDOWN_BASE = 60
COOLDOWN_MAX = 1800

# Identifiants de dataItems (ariston/const.py : DeviceProperties / ThermostatProperties)
PLANT_ITEMS = ["PlantMode", "IsHeatingPumpOn", "HeatingCircuitPressure", "OutsideTemp", "DhwTemp", "DhwStorageTemperature", "DhwMode", "Holiday"]
ZONE_ITEMS = ["ZoneMeasuredTemp", "ZoneDesiredTemp", "ZoneComfortTemp", "ZoneEconomyTemp",
              "ZoneMode", "ZoneHeatRequest"]


class AristonError(Exception):
    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


class AuthError(AristonError):
    pass


class RateLimited(AristonError):
    def __init__(self, retry_after: float):
        super().__init__(f"Ariston NET limite les requêtes : nouvel essai dans {int(retry_after)} s", 429)
        self.retry_after = retry_after


class BreakerState:
    """État du disjoncteur 429, persistable (voir Store)."""

    def __init__(self, blocked_until: float = 0.0, streak: int = 0):
        self.blocked_until = blocked_until
        self.streak = streak


class AristonClient:
    def __init__(self, username: str, password: str, *, api_url: str = DEFAULT_API_URL,
                 user_agent: str = DEFAULT_USER_AGENT, breaker: Optional[BreakerState] = None,
                 on_breaker_change: Optional[Callable[[BreakerState], None]] = None,
                 min_spacing: float = 1.0, timeout: float = 60.0, clock: Callable[[], float] = time.time,
                 sleep=asyncio.sleep):
        self._usr = username
        self._pwd = password
        self._url = api_url if api_url.endswith("/") else api_url + "/"
        self._ua = user_agent
        self._token = ""
        self.breaker = breaker or BreakerState()
        self._on_breaker = on_breaker_change
        self._lock = asyncio.Lock()
        self._spacing = min_spacing
        self._last = 0.0
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._clock = clock
        self._sleep = sleep
        self.request_count = 0  # compteur total (tests / journal)

    def __repr__(self) -> str:  # jamais d'identifiants dans une trace
        return "AristonClient(<masqué>)"

    # ---------- bas niveau ----------
    def _check_breaker(self) -> None:
        remaining = self.breaker.blocked_until - self._clock()
        if remaining > 0:
            raise RateLimited(remaining)

    def _note_429(self, body: str, headers) -> float:
        m = _BLOCKED_RE.search(body or "")
        wait: Optional[float] = float(m.group(1)) + 1 if m else None
        if wait is None:
            ra = headers.get("Retry-After") if headers else None
            if ra and ra.strip().isdigit():
                wait = float(ra.strip()) + 1
        if wait is None:
            self.breaker.streak += 1
            wait = min(COOLDOWN_MAX, COOLDOWN_BASE * 2 ** min(self.breaker.streak - 1, 5))
        self.breaker.blocked_until = max(self.breaker.blocked_until, self._clock() + wait)
        LOG.warning("Ariston NET : HTTP 429, aucune requête pendant %d s", int(wait))
        if self._on_breaker:
            self._on_breaker(self.breaker)
        return wait

    async def _raw(self, method: str, path: str, body: Any = None, auth: bool = True) -> tuple[int, Any, str]:
        self._check_breaker()
        gap = self._last + self._spacing - self._clock()
        if gap > 0:
            await self._sleep(gap)
        headers = {"User-Agent": self._ua, "ar.authToken": self._token if auth else ""}
        self.request_count += 1
        LOG.debug("Ariston %s %s", method, path.split("?")[0])
        try:
            async with aiohttp.ClientSession(timeout=self._timeout) as session:
                async with session.request(method, self._url + path, json=body, headers=headers) as resp:
                    text = await resp.text()
                    self._last = self._clock()
                    if resp.status == 429:
                        raise RateLimited(self._note_429(text, resp.headers))
                    data = None
                    if resp.status < 300 and text.strip():
                        try:
                            data = await resp.json(content_type=None)
                        except ValueError:
                            data = None
                    return resp.status, data, text
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            self._last = self._clock()
            raise AristonError(f"Réseau : {type(err).__name__}") from None

    async def _login_locked(self) -> None:
        status, data, _ = await self._raw("POST", "accounts/login", {"usr": self._usr, "pwd": self._pwd}, auth=False)
        if status >= 300 or not isinstance(data, dict) or not data.get("token"):
            raise AuthError("Connexion Ariston NET refusée (identifiants ?)", status)
        self._token = str(data["token"])
        if self.breaker.streak:
            self.breaker.streak = 0
            if self._on_breaker:
                self._on_breaker(self.breaker)

    async def _call(self, method: str, path: str, body: Any = None) -> Any:
        async with self._lock:
            if not self._token:
                await self._login_locked()
            status, data, _ = await self._raw(method, path, body)
            if status == 405:  # jeton expiré : une seule reconnexion
                self._token = ""
                await self._login_locked()
                status, data, _ = await self._raw(method, path, body)
                if status == 405:
                    raise AuthError("Jeton Ariston refusé après reconnexion", 405)
            if status == 404:
                return None
            if status >= 300:
                raise AristonError(f"Ariston NET a répondu HTTP {status}", status)
            if self.breaker.streak:
                self.breaker.streak = 0
                if self._on_breaker:
                    self._on_breaker(self.breaker)
            return data

    # ---------- haut niveau ----------
    async def login(self) -> None:
        async with self._lock:
            await self._login_locked()

    async def plants(self) -> list[dict]:
        data = await self._call("GET", "remote/plants")
        return list(data or [])

    async def features(self, gw: str) -> dict:
        return dict(await self._call("GET", f"remote/plants/{gw}/features") or {})

    async def get_items(self, gw: str, features: dict, zones: list[int],
                        plant_items: list[str] = PLANT_ITEMS, zone_items: list[str] = ZONE_ITEMS,
                        culture: str = "fr-FR") -> list[dict]:
        items = [{"id": i, "zn": 0} for i in plant_items]
        for z in zones:
            items += [{"id": i, "zn": z} for i in zone_items]
        data = await self._call("POST", f"remote/dataItems/{gw}/get?umsys=si",
                                {"useCache": False, "items": items, "features": features, "culture": culture})
        if isinstance(data, dict):
            return list(data.get("items") or [])
        return []

    async def set_item(self, gw: str, features: dict, item_id: str, zone: int, value: float,
                       prev_value: Any) -> bool:
        data = await self._call("POST", f"remote/dataItems/{gw}/set?umsys=si", {
            "items": [{"id": item_id, "prevValue": prev_value, "value": value, "zone": zone}],
            "features": features,
        })
        if isinstance(data, dict) and "success" in data:
            return bool(data["success"])
        return True

    async def consumption_sequences(self, gw: str, usages: str = "Ch%2CDhw") -> list[dict]:
        data = await self._call("GET", f"remote/reports/{gw}/consSequencesApi8?usages={usages}")
        return list(data or [])


ENUM_ITEMS = ("PlantMode", "ZoneMode", "DhwMode")   # énumérations : la vraie API les renvoie en flottants (2.0)


def as_int(v: Any) -> Any:
    """2.0 -> 2 ; toute valeur non entière est rendue telle quelle."""
    if isinstance(v, bool):
        return v
    if isinstance(v, float) and v == int(v):
        return int(v)
    if isinstance(v, str):
        try:
            f = float(v)
            return int(f) if f == int(f) else v
        except ValueError:
            return v
    return v


def item_value(items: list[dict], item_id: str, zone: int = 0, key: str = "value", default: Any = None) -> Any:
    for it in items:
        if it.get("id") == item_id and int(it.get("zone", it.get("zn", 0)) or 0) == zone:
            v = it.get(key, default)
            if item_id in ENUM_ITEMS:
                if key == "value":
                    return as_int(v)
                if key == "options" and isinstance(v, list):
                    return [as_int(o) for o in v]
            return v
    return default
