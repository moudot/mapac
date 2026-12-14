"""Logique métier : compte Ariston, état, paliers, consigne manuelle, marche/arrêt, pression, consommation."""
from __future__ import annotations

import asyncio
import json
import math
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

import aiohttp

from . import costs, engine
from .ariston_client import AristonClient, AristonError, AuthError, BreakerState, RateLimited, item_value
from .config import Config
from .security import SecretBox
from .store import Store

LOG = logging.getLogger("mapac.controller")

GALEVO = 3
ZONE_MODE_OFF, ZONE_MODE_MANUAL = 0, 2   # ariston/const.py ZoneMode
PLANT_MODE_OFF = 5                        # ariston/const.py PlantMode.OFF
# ariston/const.py PlantMode : SUMMER 0 (eau chaude seule), WINTER 1 (chauffage + eau chaude),
# HEATING_ONLY 2, COOLING 3, COOLING_ONLY 4, OFF 5, HOLIDAY 6 ; usage repris de HA climate.async_set_hvac_mode
PLANT_MODE_FOR = {(True, True): 1, (True, False): 2, (False, True): 0, (False, False): 5}
PLANT_STATE = {0: (False, True), 1: (True, True), 2: (True, False), 3: (True, True), 4: (True, False),
               5: (False, False), 6: (False, False)}
ZONE_MODE_TEXT = {0: "Arrêt", 1: "Manuel nuit", 2: "Manuel", 3: "Programmé"}
PLANT_MODE_TEXT = {0: "Été (ECS seule)", 1: "Hiver", 2: "Chauffage seul", 3: "Rafraîchissement",
                   4: "Rafraîchissement seul", 5: "Arrêt", 6: "Vacances"}
ENERGY_LABELS = {1: "Chauffage – énergie", 2: "ECS – énergie", 3: "Rafraîchissement – énergie",
                 7: "Chauffage – gaz", 8: "ECS – électricité PAC", 9: "ECS – électricité résistance",
                 10: "ECS – gaz", 20: "Chauffage – électricité", 21: "ECS – électricité"}
TWO_HOUR_TYPES = {7, 10, 20, 21}  # GALEVO : séquences par 2 h (cf. HA energy.py _GALEVO_TWO_HOUR_TYPES)
RETRY_DELAYS = [120, 600, 1800]
DEFAULT_SETTINGS = {"default_temp": 17.0, "pressure_min": 1.0, "pressure_max": 2.5,
                    "pressure_interval_min": 15, "energy_enabled": True}


ENERGY_REFRESH_MIN_INTERVAL_S = 300


class EnergyRefreshLimited(Exception):
    def __init__(self, retry_after: int):
        super().__init__(retry_after)
        self.retry_after = retry_after


class UserError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _f(v: Any) -> Optional[float]:
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


class Controller:
    def __init__(self, cfg: Config, store: Store, box: SecretBox, *,
                 client_factory: Optional[Callable[..., AristonClient]] = None,
                 clock: Callable[[], float] = time.time, sleep=asyncio.sleep):
        self.cfg = cfg
        self.db = store
        self.box = box
        self.tz = ZoneInfo(cfg.timezone)
        self.clock = clock
        self.sleep = sleep
        self._factory = client_factory or (lambda usr, pwd, **kw: AristonClient(usr, pwd, **kw))
        self._client: Optional[AristonClient] = None
        self.lock = asyncio.Lock()       # une action Ariston à la fois
        self.wake = asyncio.Event()      # réveille le planificateur
        try:
            self.fix_energy_grid()
        except Exception as e:  # noqa: BLE001
            LOG.warning("Correction de la grille énergie impossible : %s", e)
        try:
            self.migrate_energy_v127()
        except Exception as e:  # noqa: BLE001
            LOG.warning("Migration énergie 1.2.7 impossible : %s", e)
        try:
            self.migrate_energy_v128()
        except Exception as e:  # noqa: BLE001
            LOG.warning("Migration énergie 1.2.8 impossible : %s", e)

    # ================= utilitaires =================
    def now(self) -> datetime:
        return datetime.fromtimestamp(self.clock(), self.tz)

    def settings(self) -> dict:
        s = dict(DEFAULT_SETTINGS)
        s.update(self.db.get("settings", {}))
        return s

    def update_settings(self, changes: dict, admin: bool) -> dict:
        s = self.settings()
        allowed = set(DEFAULT_SETTINGS) if admin else {"default_temp"}
        for k, v in changes.items():
            if k not in DEFAULT_SETTINGS:
                raise UserError(400, f"Réglage inconnu : {k}")
            if k not in allowed:
                raise UserError(403, "Réservé aux administrateurs.")
            s[k] = v
        try:
            s["default_temp"] = float(s["default_temp"])
            s["pressure_min"] = float(s["pressure_min"])
            s["pressure_max"] = float(s["pressure_max"])
            s["pressure_interval_min"] = int(s["pressure_interval_min"])
            s["energy_enabled"] = bool(s["energy_enabled"])
        except (TypeError, ValueError):
            raise UserError(400, "Valeur invalide.") from None
        if not 5 <= s["default_temp"] <= 30:
            raise UserError(400, "Température hors plages : 5 à 30 °C.")
        if not 0 <= s["pressure_min"] < s["pressure_max"] <= 6:
            raise UserError(400, "Seuils de pression invalides (0 ≤ min < max ≤ 6 bar).")
        if s["pressure_interval_min"] < 5:
            raise UserError(400, "Intervalle de surveillance : 5 minutes minimum.")
        self.db.put("settings", s)
        self.wake.set()
        return s

    def ariston_configured(self) -> bool:
        return self.db.get("ariston_creds") is not None and self.db.get("installation") is not None

    def _breaker(self) -> BreakerState:
        b = self.db.get("breaker", {})
        return BreakerState(float(b.get("blocked_until", 0)), int(b.get("streak", 0)))

    def _save_breaker(self, b: BreakerState) -> None:
        self.db.put("breaker", {"blocked_until": b.blocked_until, "streak": b.streak})

    def _make_client(self, usr: str, pwd: str) -> AristonClient:
        return self._factory(usr, pwd, api_url=self.cfg.api_url, breaker=self._breaker(),
                             on_breaker_change=self._save_breaker, clock=self.clock, sleep=self.sleep)

    def client(self) -> AristonClient:
        if self._client is None:
            sealed = self.db.get("ariston_creds")
            if sealed is None:
                raise UserError(409, "Compte Ariston non configuré (Administration > Compte Ariston).")
            creds = json.loads(self.box.open(sealed))
            self._client = self._make_client(creds["usr"], creds["pwd"])
        return self._client

    def _installation(self) -> dict:
        inst = self.db.get("installation")
        if inst is None:
            raise UserError(409, "Compte Ariston non configuré (Administration > Compte Ariston).")
        return inst

    # ================= compte Ariston (super admin) =================
    async def connect_ariston(self, usr: str, pwd: str) -> dict:
        usr, pwd = (usr or "").strip(), pwd or ""
        if not usr or not pwd:
            raise UserError(400, "Identifiant et mot de passe Ariston NET obligatoires.")
        async with self.lock:
            client = self._make_client(usr, pwd)
            try:
                await client.login()
                plants = await client.plants()
                galevo = [p for p in plants if p.get("sys") == GALEVO]
                if not galevo:
                    raise UserError(422, "Aucune installation GALEVO (PAC / chaudière Ariston NET) sur ce compte.")
                plant = galevo[0]
                features = await client.features(plant["gw"])
            except AuthError:
                raise UserError(401, "Ariston NET refuse ces identifiants.") from None
            except RateLimited as e:
                raise UserError(429, str(e)) from None
            except AristonError as e:
                raise UserError(502, f"Ariston NET injoignable : {e}") from None
            self.db.put("ariston_creds", self.box.seal(json.dumps({"usr": usr, "pwd": pwd})))
            self.db.put("plants", [{"gw": p["gw"], "name": p.get("name") or p["gw"], "sys": p.get("sys")} for p in galevo])
            self._store_installation(plant, features)
            self._client = client
            self.db.put("ariston_status", {"ok": True, "at": self.clock(), "message": "Connecté"})
        self.journal("connexion_ariston", None, None, "OK", "Compte Ariston NET connecté", client.request_count, actor=None)
        self.wake.set()
        return self.ariston_status()

    def _store_installation(self, plant: dict, features: dict, zone: Optional[int] = None) -> None:
        zones = [{"num": int(z.get("num")), "name": z.get("name") or f"Zone {z.get('num')}"}
                 for z in (features.get("zones") or []) if not z.get("isHidden")]
        if not zones:
            zones = [{"num": 1, "name": "Zone 1"}]
        nums = [z["num"] for z in zones]
        self.db.put("installation", {"gw": plant["gw"], "name": plant.get("name") or plant["gw"],
                                     "zones": zones, "zone": zone if zone in nums else nums[0],
                                     "features": features, "hp": bool(features.get("hpSys"))})

    async def select_installation(self, gw: str, zone: Optional[int]) -> dict:
        plants = self.db.get("plants", [])
        plant = next((p for p in plants if p["gw"] == gw), None)
        if plant is None:
            raise UserError(404, "Installation inconnue.")
        async with self.lock:
            try:
                features = await self.client().features(gw)
            except AristonError as e:
                raise UserError(502 if not isinstance(e, RateLimited) else 429, str(e)) from None
            self._store_installation(plant, features, zone)
        self.db.delete("snapshot")
        self.db.delete("last_applied")
        self.wake.set()
        return self.installation_public()

    async def test_ariston(self) -> dict:
        async with self.lock:
            try:
                await self.client().login()
                st = {"ok": True, "at": self.clock(), "message": "Connexion réussie"}
            except AuthError:
                st = {"ok": False, "at": self.clock(), "message": "Identifiants refusés par Ariston NET"}
            except AristonError as e:
                st = {"ok": False, "at": self.clock(), "message": str(e)}
        self.db.put("ariston_status", st)
        return self.ariston_status()

    def disconnect_ariston(self) -> None:
        for k in ("ariston_creds", "installation", "plants", "snapshot", "last_applied", "pending_at",
                  "retry", "override", "power", "ariston_status"):
            self.db.delete(k)
        self._client = None
        self.journal("deconnexion_ariston", None, None, "OK", "Compte Ariston NET déconnecté", 0)

    def ariston_status(self) -> dict:
        st = self.db.get("ariston_status", {})
        return {"configured": self.ariston_configured(), "last_test_ok": st.get("ok"),
                "last_test_at": st.get("at"), "message": st.get("message"),
                "plants": self.db.get("plants", []), "installation": self.installation_public()}

    def installation_public(self) -> Optional[dict]:
        inst = self.db.get("installation")
        if inst is None:
            return None
        return {k: inst[k] for k in ("gw", "name", "zones", "zone", "hp")}

    # ================= lecture d'état (1 requête) =================
    async def _read(self) -> list[dict]:
        inst = self._installation()
        items = await self.client().get_items(inst["gw"], inst["features"], [z["num"] for z in inst["zones"]])
        self._snapshot(items)
        return items

    def _snapshot(self, items: list[dict]) -> dict:
        inst = self._installation()
        z = inst["zone"]
        snap = {
            "at": self.clock(),
            "zone": z,
            "measured": _f(item_value(items, "ZoneMeasuredTemp", z)),
            "desired": _f(item_value(items, "ZoneDesiredTemp", z)),
            "comfort": _f(item_value(items, "ZoneComfortTemp", z)),
            "economy": _f(item_value(items, "ZoneEconomyTemp", z)),
            "comfort_min": _f(item_value(items, "ZoneComfortTemp", z, "min")),
            "comfort_max": _f(item_value(items, "ZoneComfortTemp", z, "max")),
            "comfort_step": _f(item_value(items, "ZoneComfortTemp", z, "step")),
            "zone_mode": item_value(items, "ZoneMode", z),
            "zone_mode_options": item_value(items, "ZoneMode", z, "options") or [],
            "heat_request": item_value(items, "ZoneHeatRequest", z),
            "hp_on": item_value(items, "IsHeatingPumpOn", 0),
            "plant_mode": item_value(items, "PlantMode", 0),
            "plant_mode_options": item_value(items, "PlantMode", 0, "options") or [],
            "pressure": _f(item_value(items, "HeatingCircuitPressure", 0)),
            "outside": _f(item_value(items, "OutsideTemp", 0)),
            "dhw": _f(item_value(items, "DhwTemp", 0)),
            "dhw_storage": self._storage(items),
        }
        self.db.put("snapshot", snap)
        self._log_temperatures(snap)
        pw = self.db.get("power", {})
        if snap["plant_mode"] is not None and not (pw.get("scope") == "zone" and pw.get("off")):
            h, d = self.plant_state(snap["plant_mode"])  # suit aussi les changements faits depuis l'appli Ariston
            if pw.get("off", False) != (not h) or pw.get("dhw_off", False) != (not d):
                self.db.put("power", {"off": not h, "dhw_off": not d, "at": snap["at"]})
        self.db.put("last_read_at", snap["at"])
        if snap["pressure"] is not None:
            self.db.x("INSERT OR REPLACE INTO pressure(at,bar) VALUES(?,?)", (snap["at"], snap["pressure"]))
            self._check_pressure(snap["pressure"])
        return snap

    @staticmethod
    def _storage(items: list[dict]) -> Optional[float]:
        """Température mesurée du ballon (DhwStorageTemperature), ignorée si = max (sonde absente, cf. lib)."""
        v = _f(item_value(items, "DhwStorageTemperature", 0))
        mx = _f(item_value(items, "DhwStorageTemperature", 0, "max"))
        return None if v is None or (mx is not None and v == mx) else v

    async def refresh(self, force: bool = False) -> dict:
        """Lecture à la demande (ouverture de l'appli, « tirer pour actualiser »)."""
        last = self.db.get("last_read_at", 0)
        if force or self.clock() - last >= self.cfg.min_refresh_s:
            async with self.lock:
                try:
                    await self._read()
                except RateLimited as e:
                    raise UserError(429, str(e)) from None
                except AristonError as e:
                    raise UserError(502, str(e)) from None
        return self.status()

    # ================= scénarios =================
    def scenarios(self) -> list[engine.Scenario]:
        out = []
        for r in self.db.q("SELECT * FROM scenarios ORDER BY position, id"):
            raw = json.loads(r["plages"])
            mk = lambda ps: [engine.Plage(int(p["start"]), int(p["end"]), float(p["temp"])) for p in ps]
            if isinstance(raw, dict):
                sched = {int(d): mk(ps) for d, ps in raw.items() if ps}
                out.append(engine.Scenario(r["id"], r["name"], bool(r["enabled"]), sorted(sched), [], sched))
            else:  # format 1.1.0 non migré
                out.append(engine.Scenario(r["id"], r["name"], bool(r["enabled"]), json.loads(r["days"]), mk(raw)))
        return out

    @staticmethod
    def scenario_public(s: engine.Scenario) -> dict:
        dp = s.day_plages()
        return {"id": s.id, "name": s.name, "enabled": s.enabled, "days": sorted(dp),
                "schedule": {str(d): [{"start": p.start, "end": p.end, "temp": p.temp} for p in dp.get(d, [])]
                             for d in range(1, 8)}}

    @staticmethod
    def _parse_scenario(body: dict, sid: int = 0) -> engine.Scenario:
        mk = lambda ps: [engine.Plage(int(p["start"]), int(p["end"]), round(float(p["temp"]) * 2) / 2) for p in ps]
        try:
            name = str(body.get("name", "")).strip()[:60]
            enabled = bool(body.get("enabled", True))
            if isinstance(body.get("schedule"), dict):
                sched = {int(d): mk(ps) for d, ps in body["schedule"].items() if ps}
            else:  # ancien format : mêmes plages pour les jours choisis
                plages = mk(body.get("plages", []))
                sched = {int(d): plages for d in body.get("days", [])} if plages else {}
            s = engine.Scenario(sid, name, enabled, sorted(sched), [], sched or {0: []})
        except (KeyError, TypeError, ValueError, AttributeError):
            raise UserError(400, "Scénario mal formé.") from None
        if s.schedule == {0: []}:
            s.schedule = {}
            s.days = []
        errors = engine.validate_scenario(s)
        if errors:
            raise UserError(400, " ".join(errors))
        return s

    def save_scenario(self, body: dict, sid: Optional[int] = None) -> dict:
        s = self._parse_scenario(body, sid or 0)
        dp = s.day_plages()
        days = json.dumps(sorted(dp))
        sched = json.dumps({str(d): [p.__dict__ for p in ps] for d, ps in dp.items()})
        if sid is None:
            pos = (self.db.one("SELECT COALESCE(MAX(position),0)+1 p FROM scenarios")["p"])
            sid = self.db.x("INSERT INTO scenarios(name,enabled,days,plages,position) VALUES(?,?,?,?,?)",
                            (s.name, int(s.enabled), days, sched, pos))
        elif not self.db.x("UPDATE scenarios SET name=?, enabled=?, days=?, plages=? WHERE id=?",
                           (s.name, int(s.enabled), days, sched, sid)):
            raise UserError(404, "Scénario inconnu.")
        self.wake.set()
        s.id = sid
        return {"scenario": self.scenario_public(s), "overlaps": self.overlaps()}

    def duplicate_scenario(self, sid: int) -> dict:
        src = next((x for x in self.scenarios() if x.id == sid), None)
        if src is None:
            raise UserError(404, "Scénario inconnu.")
        body = self.scenario_public(src)
        body.update(name=(src.name + " (copie)")[:60], enabled=False)  # désactivée : pas de chevauchement immédiat
        return self.save_scenario(body)

    def delete_scenario(self, sid: int) -> None:
        if not self.db.x("DELETE FROM scenarios WHERE id=?", (sid,)):
            raise UserError(404, "Scénario inconnu.")
        self.wake.set()

    def overlaps(self) -> list[dict]:
        return [{"day": o.day, "start": o.start, "end": o.end, "first": o.first, "second": o.second,
                 "text": o.describe()} for o in engine.find_overlaps(self.scenarios())]

    # ================= cible effective =================
    def _override(self) -> Optional[engine.Override]:
        o = self.db.get("override")
        if not o:
            return None
        until = datetime.fromtimestamp(o["until"], self.tz) if o.get("until") else None
        return engine.Override(float(o["temp"]), until, datetime.fromtimestamp(o["set_at"], self.tz))

    def _power_off(self) -> bool:
        return bool(self.db.get("power", {}).get("off"))

    def effective(self) -> engine.Effective:
        return engine.effective(self.scenarios(), self.settings()["default_temp"], self.now(),
                                self._override(), self._power_off())

    # ================= écriture d'une consigne (2 à 4 requêtes) =================
    async def apply(self, temp: float, kind: str, planned_at: Optional[float], actor: Optional[str]) -> dict:
        inst = self._installation()
        client = self.client()
        z = inst["zone"]
        before = client.request_count
        entry: dict[str, Any] = {"kind": kind, "planned_at": planned_at, "zone": z, "requested": temp}
        try:
            items = await client.get_items(inst["gw"], inst["features"], [zz["num"] for zz in inst["zones"]])
            self._snapshot(items)
            mode = item_value(items, "ZoneMode", z)
            options = item_value(items, "ZoneMode", z, "options") or []
            entry["zone_mode_before"] = mode
            if mode != ZONE_MODE_MANUAL and (not options or ZONE_MODE_MANUAL in options):
                await client.set_item(inst["gw"], inst["features"], "ZoneMode", z, ZONE_MODE_MANUAL, mode)
            prev = item_value(items, "ZoneComfortTemp", z)
            await client.set_item(inst["gw"], inst["features"], "ZoneComfortTemp", z, temp, prev)
            if self.cfg.verify_delay_s > 0:
                await self.sleep(self.cfg.verify_delay_s)
            items2 = await client.get_items(inst["gw"], inst["features"], [zz["num"] for zz in inst["zones"]])
            snap = self._snapshot(items2)
            entry.update(read_desired=snap["desired"], read_comfort=snap["comfort"], zone_mode_after=snap["zone_mode"])
            if snap["desired"] is not None and abs(snap["desired"] - temp) < 0.05:
                entry.update(result="OK", message="Consigne confirmée (ZoneDesiredTemp relu)")
            else:
                entry.update(result="ECART", message=(
                    f"Écrit {temp:.1f} °C mais ZoneDesiredTemp relu = {snap['desired']} "
                    f"(mode {ZONE_MODE_TEXT.get(snap['zone_mode'], snap['zone_mode'])}) ; "
                    "délai de la passerelle ou mode programmé ?"))
            self.db.put("last_applied", {"temp": temp, "at": self.clock()})
        except RateLimited as e:
            entry.update(result="BLOQUE_429", message=str(e))
            entry["retry_after"] = e.retry_after
        except AuthError as e:
            entry.update(result="ECHEC", message=f"Authentification Ariston : {e}")
            self.db.put("ariston_status", {"ok": False, "at": self.clock(), "message": str(e)})
        except AristonError as e:
            entry.update(result="ECHEC", message=str(e))
        entry["requests"] = client.request_count - before
        self.journal(entry["kind"], entry.get("planned_at"), temp, entry["result"], entry.get("message"),
                     entry["requests"], zone=z, read_desired=entry.get("read_desired"),
                     read_comfort=entry.get("read_comfort"), mode_before=entry.get("zone_mode_before"),
                     mode_after=entry.get("zone_mode_after"), actor=actor)
        return entry

    # ================= actions utilisateur =================
    async def manual(self, temp: float, until: str, actor: str) -> dict:
        self._installation()
        if self._power_off():
            raise UserError(409, "La PAC est éteinte : rallume-la d'abord.")
        try:
            temp = round(float(temp) * 2) / 2
        except (TypeError, ValueError):
            raise UserError(400, "Température invalide.") from None
        if not 5 <= temp <= 35:
            raise UserError(400, "Température hors limites (5–35 °C).")
        now = self.now()
        nxt = engine.next_palier(self.scenarios(), self.settings()["default_temp"], now)
        if isinstance(until, str) and until in ("next", "resume"):
            until_ts = nxt.at.timestamp() if (until == "next" and nxt) else None
        else:   # 1.2.4 : horodatage (secondes epoch ou ISO 8601) = « jusqu'à… », puis retour au programme
            until_ts = self._parse_until(until, now)
        self.db.put("override", {"temp": temp, "until": until_ts, "set_at": self.clock()})
        async with self.lock:
            res = await self.apply(temp, "manuel", self.clock(), actor)
        self.db.delete("pending_at")
        self.wake.set()
        return {"result": res, "status": self.status()}

    def _parse_until(self, until, now: datetime) -> float:
        try:
            if isinstance(until, bool):
                raise ValueError
            if isinstance(until, (int, float)):
                ts = float(until)
            else:
                txt = str(until).strip()
                try:
                    ts = float(txt)
                except ValueError:
                    d = datetime.fromisoformat(txt.replace("Z", "+00:00"))
                    ts = (d if d.tzinfo else d.replace(tzinfo=self.tz)).timestamp()
        except (TypeError, ValueError):
            raise UserError(400, "Durée : « next », « resume » ou un horodatage (secondes ou ISO 8601).") from None
        if not math.isfinite(ts) or ts <= now.timestamp():
            raise UserError(400, "L'heure de fin doit être dans le futur.")
        if ts > now.timestamp() + 7 * 86400:
            raise UserError(400, "L'heure de fin doit être dans les 7 jours.")
        return ts

    async def resume(self, actor: str) -> dict:
        self.db.delete("override")
        self.db.delete("last_applied")
        self.journal("reprise", None, None, "OK", "Reprise des scénarios", 0, actor=actor)
        await self.tick(actor=actor)
        return self.status()

    # ================= marche / arrêt : chauffage et eau chaude =================
    @staticmethod
    def plant_state(mode: Any) -> tuple[bool, bool]:
        """PlantMode -> (chauffage, eau chaude), comme python-ariston-api / Home Assistant (climate.py)."""
        return PLANT_STATE.get(mode, (True, True))

    async def set_power(self, heating: Optional[bool], dhw: Optional[bool], actor: str) -> dict:
        """Chauffage et eau chaude indépendants, via PlantMode uniquement :
        hiver (1) = les deux, chauffage seul (2), été (0) = eau chaude seule, arrêt (5)."""
        inst = self._installation()
        z = inst["zone"]
        async with self.lock:
            client = self.client()
            before = client.request_count
            want: tuple[bool, bool] = (True, True)
            try:
                items = await client.get_items(inst["gw"], inst["features"], [zz["num"] for zz in inst["zones"]])
                self._snapshot(items)
                cur_mode = item_value(items, "PlantMode", 0)
                cur = self.plant_state(cur_mode)
                legacy = self.db.get("power", {})
                if legacy.get("scope") == "zone" and legacy.get("off"):
                    cur = (False, cur[1])  # arrêt 1.1.0 par ZoneMode = OFF
                want = (cur[0] if heating is None else bool(heating), cur[1] if dhw is None else bool(dhw))
                target = PLANT_MODE_FOR[want]
                opts = item_value(items, "PlantMode", 0, "options") or []
                if opts and target not in opts:
                    raise UserError(422, f"Cette installation ne propose pas « {PLANT_MODE_TEXT[target]} » "
                                         f"(PlantMode {target} absent des options {opts}).")
                changes = []
                if target != cur_mode:
                    await client.set_item(inst["gw"], inst["features"], "PlantMode", 0, target, cur_mode)
                    changes.append(f"PlantMode {cur_mode} -> {target}")
                if want[0] and item_value(items, "ZoneMode", z) == ZONE_MODE_OFF:
                    await client.set_item(inst["gw"], inst["features"], "ZoneMode", z, ZONE_MODE_MANUAL, ZONE_MODE_OFF)
                    changes.append("ZoneMode 0 -> 2")
                self.db.put("power", {"off": not want[0], "dhw_off": not want[1], "at": self.clock()})
                if want[0]:
                    self.db.delete("last_applied")
                if changes:
                    if self.cfg.verify_delay_s > 0:
                        await self.sleep(self.cfg.verify_delay_s)
                    snap = self._snapshot(await client.get_items(inst["gw"], inst["features"], [zz["num"] for zz in inst["zones"]]))
                    got = snap["plant_mode"]
                    result = "OK" if got == target else "ECART"
                    msg = f"{', '.join(changes)} — relu : {PLANT_MODE_TEXT.get(got, got)}"
                else:
                    result, msg = "OK", "Déjà dans cet état, aucune écriture"
                msg = f"Chauffage {'marche' if want[0] else 'arrêt'}, eau chaude {'marche' if want[1] else 'arrêt'} : " + msg
            except RateLimited as e:
                result, msg = "BLOQUE_429", str(e)
            except AristonError as e:
                result, msg = "ECHEC", str(e)
            self.journal("marche_arret", self.clock(), None, result, msg, client.request_count - before, zone=z, actor=actor)
        if result not in ("OK", "ECART"):
            raise UserError(429 if result == "BLOQUE_429" else 502, msg)
        self.wake.set()
        if want[0]:
            await self.tick(actor=actor)
        return self.status()

    async def power(self, on: bool, scope: str, actor: str) -> dict:
        """API 1.1.0 conservée : zone = chauffage seul ; plant = chauffage et eau chaude."""
        if scope == "plant":
            return await self.set_power(on, on, actor)
        return await self.set_power(on, None, actor)

    async def tick(self, actor: Optional[str] = None) -> Optional[float]:
        """Un passage du planificateur. Retourne le nombre de secondes avant le prochain réveil utile."""
        if self.clock() - self.db.get("purged_at", 0) >= 86400:
            self.purge()
        if not self.ariston_configured():
            return 300.0
        now = self.now()
        o = self.db.get("override")
        if o and o.get("until") and o["until"] <= now.timestamp():
            self.db.delete("override")
            self.db.delete("last_applied")
            self.journal("fin_manuel", o["until"], None, "OK", "Fin de la consigne manuelle", 0)
        eff = self.effective()
        retry = self.db.get("retry")
        waits = [300.0]
        if retry and retry["at"] > now.timestamp():
            waits.append(retry["at"] - now.timestamp())
        else:
            pending = self.db.get("pending_at")
            pending_dt = datetime.fromtimestamp(pending, self.tz) if pending else None
            last = self.db.get("last_applied")
            d = engine.decide(eff, last["temp"] if last else None, pending_dt, now)
            if retry:
                d = engine.Decision(eff.temp, "nouvel_essai", retry.get("planned_at"))
            if d.apply_temp is not None:
                planned = d.planned_at.timestamp() if isinstance(d.planned_at, datetime) else d.planned_at
                async with self.lock:
                    res = await self.apply(d.apply_temp, d.kind, planned, actor)
                if res["result"] in ("OK", "ECART"):
                    self.db.delete("retry")
                else:
                    n = (retry or {}).get("n", 0)
                    if res["result"] == "BLOQUE_429":
                        delay = float(res.get("retry_after") or 60) + 5
                    elif n < len(RETRY_DELAYS):
                        delay = RETRY_DELAYS[n]
                    else:
                        delay = None
                    if delay is None:
                        self.db.delete("retry")
                        self.alert("palier", "alerte", f"Consigne {d.apply_temp:.1f} °C non appliquée après plusieurs essais.")
                        self.db.put("last_applied", {"temp": d.apply_temp, "at": self.clock(), "failed": True})
                    else:
                        self.db.put("retry", {"n": n + 1, "at": self.clock() + delay, "planned_at": planned})
                        waits.append(delay)
            eff = self.effective()
            self.db.put("pending_at", eff.next_at.timestamp() if eff.next_at else None)
            if eff.next_at:
                waits.append(max(1.0, eff.next_at.timestamp() - self.clock()))
        # disjoncteur 429 ouvert : aucune lecture de fond avant la fin du blocage
        blocked = self._breaker().blocked_until - self.clock()
        if blocked > 0:
            waits.append(blocked + 1)
            return min(waits)
        # surveillance de la pression (une lecture dataItems, partagée avec l'état)
        interval = max(5, int(self.settings()["pressure_interval_min"])) * 60
        last_read = self.db.get("last_read_at", 0)
        if self.clock() - last_read >= interval:
            async with self.lock:
                try:
                    await self._read()
                except AristonError as e:
                    LOG.warning("Lecture périodique impossible : %s", e)
                    self.db.put("last_read_at", self.clock())  # pas de rafale : on attend l'intervalle suivant
        waits.append(max(1.0, interval - (self.clock() - self.db.get("last_read_at", 0))))
        # consommation (1 requête par heure au plus)
        if self.settings()["energy_enabled"]:
            last_e = self.db.get("energy_fetched_at", 0)
            if self.clock() - last_e >= 3600:
                self.db.put("energy_fetched_at", self.clock())
                async with self.lock:
                    try:
                        await self.fetch_energy()
                    except AristonError as e:
                        LOG.warning("Consommation indisponible : %s", e)
            waits.append(max(1.0, 3600 - (self.clock() - self.db.get("energy_fetched_at", 0))))
        return min(waits)

    # ================= pression =================
    def _check_pressure(self, bar: float) -> None:
        s = self.settings()
        state = "low" if bar < s["pressure_min"] else "high" if bar > s["pressure_max"] else "ok"
        prev = self.db.get("pressure_state", "ok")
        if state != prev:
            self.db.put("pressure_state", state)
            if state == "low":
                self.alert("pression", "alerte", f"Pression basse : {bar:.1f} bar (seuil {s['pressure_min']:.1f} bar)", bar)
            elif state == "high":
                self.alert("pression", "alerte", f"Pression haute : {bar:.1f} bar (seuil {s['pressure_max']:.1f} bar)", bar)
            else:
                self.alert("pression", "info", f"Pression revenue à la normale : {bar:.1f} bar", bar)

    def alert(self, kind: str, level: str, message: str, value: Optional[float] = None) -> int:
        aid = self.db.x("INSERT INTO alerts(at,kind,level,message,value) VALUES(?,?,?,?,?)",
                        (self.clock(), kind, level, message, value))
        LOG.info("Alerte %s : %s", kind, message)
        if self.cfg.ntfy_url and self.cfg.ntfy_topic:
            asyncio.ensure_future(self._ntfy(message, level))
        return aid

    async def _ntfy(self, message: str, level: str) -> None:
        headers = {"Title": "Ma PAC", "Priority": "high" if level == "alerte" else "default", "Tags": "thermometer"}
        if self.cfg.ntfy_token:
            headers["Authorization"] = f"Bearer {self.cfg.ntfy_token}"
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
                async with s.post(f"{self.cfg.ntfy_url}/{self.cfg.ntfy_topic}", data=message.encode(), headers=headers) as r:
                    if r.status >= 300:
                        LOG.warning("ntfy : HTTP %s", r.status)
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            LOG.warning("ntfy injoignable : %s", type(e).__name__)

    def alerts(self, after_id: int = 0, limit: int = 50) -> list[dict]:
        return [dict(r) for r in self.db.q("SELECT * FROM alerts WHERE id>? ORDER BY id DESC LIMIT ?", (after_id, limit))]

    def pressure_history(self, hours: int = 48) -> list[dict]:
        return [{"at": r["at"], "bar": r["bar"]} for r in
                self.db.q("SELECT * FROM pressure WHERE at>=? ORDER BY at", (self.clock() - hours * 3600,))]

    # ================= consommation =================
    async def fetch_energy(self) -> int:
        inst = self._installation()
        usages = "Ch%2CDhw" + ("%2CCooling" if inst.get("hp") and inst["features"].get("hpmpSys") else "")
        seqs = await self.client().consumption_sequences(inst["gw"], usages)
        # journal : k, p et nombre de valeurs non nulles de chaque séquence, y compris celles ignorées (p != 1)
        try:
            desc = "; ".join(
                f"k={q.get('k')} p={q.get('p')} non_nulles="
                + (str(sum(1 for x in q['v'] if x is not None)) if isinstance(q.get("v"), list) else "aucune liste")
                for q in seqs if isinstance(q, dict)) or "aucune"
        except Exception:  # noqa: BLE001
            desc = "format inattendu"
        LOG.info("Consommation : %d séquence(s) reçue(s) (usages %s) : %s", len(seqs), usages.replace("%2C", ","), desc[:600])
        return self.merge_energy(seqs, datetime.fromtimestamp(self.clock(), timezone.utc))

    async def refresh_energy(self) -> dict:
        """Relève tout de suite la consommation (bouton « Relever maintenant »), au plus une fois toutes les 5 minutes."""
        self._installation()
        now = self.clock()
        last = float(self.db.get("energy_manual_refresh_at", 0) or 0)
        wait = last + ENERGY_REFRESH_MIN_INTERVAL_S - now
        if 0 < wait <= ENERGY_REFRESH_MIN_INTERVAL_S:
            raise EnergyRefreshLimited(int(math.ceil(wait)))
        async with self.lock:
            now = self.clock()
            last = float(self.db.get("energy_manual_refresh_at", 0) or 0)
            wait = last + ENERGY_REFRESH_MIN_INTERVAL_S - now
            if 0 < wait <= ENERGY_REFRESH_MIN_INTERVAL_S:
                raise EnergyRefreshLimited(int(math.ceil(wait)))
            self.db.put("energy_manual_refresh_at", now)
            try:
                n = await self.fetch_energy()
            except AristonError as e:
                raise UserError(429 if isinstance(e, RateLimited) else 502, f"Relevé impossible : {e}") from None
            self.db.put("energy_fetched_at", self.clock())   # la lecture horaire automatique repart de ce relevé
        return {"stored": n, "fetched_at": self.db.get("energy_fetched_at")}

    def sequence_step(self, seq: dict, k: int) -> int:
        """Pas d'une séquence « dernières 24 h » : un champ de période éventuel, sinon ~12 valeurs = créneaux de 2 h,
        sinon la liste historique des types à 2 h (séquences de 24 valeurs couvrant 48 h)."""
        for key in ("h", "step", "hours", "bucket_hours"):
            v = seq.get(key)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and int(v) in (1, 2):
                return int(v)
        n = len(seq["v"])
        if 10 <= n <= 14:
            return 2
        return 2 if k in TWO_HOUR_TYPES else 1

    def _latest_two_hour_start(self, now_utc: datetime) -> datetime:
        """Début (UTC) du dernier créneau de 2 h terminé, sur la grille des heures paires LOCALES (heure de Paris)."""
        local = now_utc.astimezone(self.tz)
        slot = local.replace(minute=0, second=0, microsecond=0)
        slot -= timedelta(hours=slot.hour % 2)
        return (slot - timedelta(hours=2)).astimezone(timezone.utc)

    def _fallback_1_2(self, seqs: list[dict]) -> bool:
        """Sans types 20/21 (ni en base ni dans la réponse), les types 1/2 sont l'électricité consommée."""
        if self.db.q("SELECT 1 FROM energy WHERE type IN (20,21) LIMIT 1"):
            return False
        return not any(isinstance(q, dict) and q.get("k") in (20, 21) and isinstance(q.get("v"), list)
                       and any(x is not None for x in q["v"]) for q in seqs)

    def _current_two_hour_start(self, now_utc: datetime) -> datetime:
        """Début (UTC) de la tranche de 2 h en cours, sur la grille des heures paires locales."""
        local = now_utc.astimezone(self.tz)
        slot = local.replace(minute=0, second=0, microsecond=0)
        slot -= timedelta(hours=slot.hour % 2)
        return slot.astimezone(timezone.utc)

    def _imported_day_protected(self, k: int, start: int, window_start: int) -> bool:
        """1.2.7 : un jour importé (lignes hours=2) n'est remplacé que si la fenêtre relue le couvre en entier ;
        sinon on garde ses lignes et on ignore les tranches relues de ce jour. Les jours rechargés par p=1
        (kv energy_p1_days) ne sont pas des imports."""
        tz = self.tz
        day = datetime.fromtimestamp(start, tz).date()
        midnight = int(datetime.combine(day, datetime.min.time(), tz).timestamp())
        if window_start <= midnight:
            return False                                   # jour couvert depuis son début
        if day.isoformat() in (self.db.get("energy_p1_days", []) or []):
            return False
        nxt = int(datetime.combine(day + timedelta(days=1), datetime.min.time(), tz).timestamp())
        return bool(self.db.q("SELECT 1 FROM energy WHERE type=? AND hours=2 AND start_utc>=? AND start_utc<? LIMIT 1",
                              (k, midnight, nxt)))

    def merge_energy(self, seqs: list[dict], now_utc: datetime) -> int:
        """Range les séquences « dernières 24 h » (p = 1) dans l'historique, par début de créneau UTC."""
        n = 0
        hour = now_utc.replace(minute=0, second=0, microsecond=0)
        fallback = self._fallback_1_2(seqs)
        p1_days = set(self.db.get("energy_p1_days", []) or [])
        for seq in seqs:
            if seq.get("p") != 1 or not isinstance(seq.get("v"), list):
                continue
            k = int(seq.get("k"))
            v = seq["v"]
            if all(x is None for x in v):
                continue
            # 1.2.7 : sans 20/21, les types 1, 2, 24, 25 en p=1 sont par pas de 2 h quel que soit le nombre de valeurs,
            # et la dernière valeur est la tranche paire locale en cours (partielle, mise à jour au relevé suivant)
            elec_2h = fallback and k in (1, 2, 24, 25)
            step = 2 if elec_2h else self.sequence_step(seq, k)
            if elec_2h:
                # 1.2.8 : la dernière valeur est la dernière tranche paire locale terminée (ancrage sur la tranche en
                # cours en 1.2.7 : tout était décalé de +2 h)
                latest = self._latest_two_hour_start(now_utc)
            elif step == 2:
                latest = self._latest_two_hour_start(now_utc)
            else:
                latest = hour
            last = len(v) - 1
            window_start = int((latest - timedelta(hours=last * step)).timestamp())
            for i, val in enumerate(v):
                if val is None:
                    continue
                start = latest - timedelta(hours=(last - i) * step)
                st = int(start.timestamp())
                if elec_2h:
                    if self._imported_day_protected(k, st, window_start):
                        continue
                    p1_days.add(start.astimezone(self.tz).date().isoformat())
                self.db.x("INSERT INTO energy(type,start_utc,hours,value) VALUES(?,?,?,?) "
                          "ON CONFLICT(type,start_utc) DO UPDATE SET value=excluded.value, hours=excluded.hours",
                          (k, st, step, float(val)))
                n += 1
        if fallback:
            self.db.put("energy_p1_days", sorted(p1_days)[-10:])
        return n

    def migrate_energy_v127(self) -> int:
        """1.2.7, une seule fois (schéma 5) : supprime les lignes hours=1 des types 1, 2, 24, 25 (séquences de 24 valeurs
        rangées par pas de 1 h alors qu'elles sont par pas de 2 h). Les lignes hours=2 (import journalier) restent.
        Le relevé p=1 (48 h) est déclenché au prochain passage du planificateur."""
        if self.db.schema_version() < 5 or self.db.get("energy_v127"):
            return 0
        cur = self.db.q("SELECT COUNT(*) AS n FROM energy WHERE hours=1 AND type IN (1,2,24,25)")[0]["n"]
        self.db.x("DELETE FROM energy WHERE hours=1 AND type IN (1,2,24,25)")
        self.db.put("energy_v127", True)
        if cur:
            self.db.delete("energy_fetched_at")
            LOG.info("Consommation 1.2.7 : %d ligne(s) de 1 h des types 1/2/24/25 supprimée(s), relecture des 48 dernières heures", cur)
        return cur

    def migrate_energy_v128(self) -> int:
        """1.2.8, une seule fois (schéma 6) : supprime les lignes des types 1, 2, 24, 25 des dernières 48 h rangées avec
        le décalage de +2 h de la 1.2.7, sauf les jours importés non couverts en entier par la fenêtre relue.
        Relecture au prochain passage du planificateur."""
        if self.db.schema_version() < 6 or self.db.get("energy_v128"):
            return 0
        self.db.put("energy_v128", True)
        if not self.db.q("SELECT 1 FROM energy WHERE type IN (20,21) LIMIT 1"):
            now = datetime.fromtimestamp(self.clock(), timezone.utc)
            window_start = int((self._latest_two_hour_start(now) - timedelta(hours=46)).timestamp())
            rows = self.db.q("SELECT type, start_utc, hours FROM energy WHERE type IN (1,2,24,25) AND start_utc>=?", (window_start,))
            n = 0
            for r in rows:
                if r["hours"] == 2 and self._imported_day_protected(r["type"], r["start_utc"], window_start):
                    continue
                self.db.x("DELETE FROM energy WHERE type=? AND start_utc=?", (r["type"], r["start_utc"]))
                n += 1
            self.db.delete("energy_fetched_at")
            LOG.info("Consommation 1.2.8 : %d ligne(s) des dernières 48 h supprimée(s), relecture", n)
            return n
        return 0

    def fix_energy_grid(self) -> int:
        """1.2.3 : supprime les lignes mal rangées (types hors 20/21 stockés en créneaux de 1 h alors qu'ils sont en 2 h,
        ou créneaux de 2 h ancrés sur les heures paires UTC). Elles sont relues au prochain relevé (dernières 24 h)."""
        if self.db.get("energy_grid_v123"):
            return 0
        rows = self.db.q("SELECT type, start_utc, hours FROM energy")
        bad = []
        for r in rows:
            if r["hours"] == 1 and r["type"] not in (20, 21):
                bad.append((r["type"], r["start_utc"]))      # pas inconnu avant relecture : on repart du relevé
            elif r["hours"] == 2:
                loc = datetime.fromtimestamp(r["start_utc"], self.tz)
                if loc.hour % 2 or loc.minute:
                    bad.append((r["type"], r["start_utc"]))
        for t, st in bad:
            self.db.x("DELETE FROM energy WHERE type=? AND start_utc=?", (t, st))
        self.db.put("energy_grid_v123", True)
        self.db.delete("energy_fetched_at")               # relevé dès le prochain passage du planificateur
        if bad:
            LOG.info("Consommation : %d ligne(s) d'énergie mal ancrée(s) supprimée(s), relecture au prochain relevé", len(bad))
        return len(bad)

    def energy_day(self, day: str) -> dict:
        try:
            d = datetime.strptime(day, "%Y-%m-%d").date()
        except ValueError:
            raise UserError(400, "Date attendue : AAAA-MM-JJ.") from None
        start = datetime.combine(d, datetime.min.time(), self.tz)
        end = datetime.combine(d + timedelta(days=1), datetime.min.time(), self.tz)
        out = []
        for k in sorted({r["type"] for r in self.db.q("SELECT DISTINCT type FROM energy")}):
            rows = self.db.q("SELECT * FROM energy WHERE type=? AND start_utc>=? AND start_utc<? ORDER BY start_utc",
                             (k, int(start.timestamp()), int(end.timestamp())))
            buckets = [{"start": r["start_utc"], "local": datetime.fromtimestamp(r["start_utc"], self.tz).strftime("%H:%M"),
                        "hours": r["hours"], "kwh": r["value"]} for r in rows]
            out.append({"type": k, "label": ENERGY_LABELS.get(k, f"Type {k} (inconnu)"),
                        "bucket_hours": max(r["hours"] for r in rows) if rows else 1,
                        "total_kwh": round(sum(b["kwh"] for b in buckets), 3), "buckets": buckets})
        return {"date": day, "series": out, "fetched_at": self.db.get("energy_fetched_at")}

    # ================= électricité horaire estimée et coûts =================
    def _elec_hours(self, a: int, b: int) -> dict[int, dict]:
        # sans types 20/21, les types 1 (chauffage) et 2 (eau chaude) sont eux-mêmes l'électricité consommée
        alt = not self.db.q("SELECT 1 FROM energy WHERE type IN (20,21) LIMIT 1")
        rows = [dict(r) for r in self.db.q(
            "SELECT type,start_utc,hours,value FROM energy WHERE type IN (1,2,20,21) AND start_utc>=? AND start_utc<?",
            (a - 3600, b + 3600))]
        samples = [(r["at"], r["running"]) for r in self.db.q(
            "SELECT at, running FROM temperatures WHERE running IS NOT NULL AND at>=? AND at<?", (a - 7200, b + 7200))]
        return {h: v for h, v in costs.hourly_electricity(rows, fallback_1_2=alt, running=samples).items() if a <= h < b}

    def _parse_date(self, day: Optional[str]):
        try:
            return datetime.strptime(day, "%Y-%m-%d").date() if day else self.now().date()
        except ValueError:
            raise UserError(400, "Date attendue : AAAA-MM-JJ.") from None

    def electricity_day(self, day: Optional[str]) -> dict:
        d = self._parse_date(day)
        a, b = costs.local_range(self.tz, d, d + timedelta(days=1))
        hrs = self._elec_hours(a, b)
        hours = []
        for h in sorted(hrs):
            v = hrs[h]
            hours.append({"start": h, "local": datetime.fromtimestamp(h, self.tz).strftime("%H:%M"),
                          "kwh": round(v["kwh"], 4), "chauffage_kwh": round(v["chauffage"], 4),
                          "ecs_kwh": round(v["ecs"], 4), "estimated": v["estimated"],
                          "method": "+".join(sorted(v["methods"])) or "mesure"})
        return {"date": d.isoformat(), "unit": "kWh", "hours": hours, "fetched_at": self.db.get("energy_fetched_at"),
                "total_kwh": round(sum(v["kwh"] for v in hrs.values()), 4),
                "estimated": any(v["estimated"] for v in hrs.values()),
                "note": "Électricité horaire estimée : Ariston fournit des totaux par 2 h, répartis selon le fonctionnement "
                        "de la PAC relevé toutes les 15 min (à parts égales sans relevé exploitable). "
                        "Les totaux par 2 h et par jour sont exacts.",
                "source": "electricity"}

    def _pricer(self) -> costs.Pricer:
        return costs.Pricer([costs.offer_from_row(dict(r)) for r in self.db.q("SELECT * FROM tariffs")], self.tz)

    @staticmethod
    def _not_configured() -> dict:
        return {"configured": False, "message": costs.NOT_CONFIGURED}

    @staticmethod
    def _add_cats(acc: dict, cats: dict) -> None:
        for k, v in cats.items():
            a = acc.setdefault(k, {"kwh": 0.0, "eur": 0.0})
            a["kwh"] += v["kwh"]
            a["eur"] += v["eur"]

    @staticmethod
    def _cats_public(acc: dict, prices: Optional[dict] = None) -> dict:
        return {k: {"label": costs.CATEGORY_LABEL[k], "kwh": round(acc[k]["kwh"], 4), "eur": round(acc[k]["eur"], 2),
                    **({"price_eur_kwh": prices[k]} if prices and k in prices else {})}
                for k in costs.CATEGORIES if k in acc}

    def _cost_hours(self, pricer: costs.Pricer, a: int, b: int) -> dict:
        hrs = self._elec_hours(a, b)
        out, total_eur, kwh, kwh_unpriced, by_cat = [], 0.0, 0.0, 0.0, {}
        for h in sorted(hrs):
            v = hrs[h]
            r = pricer.hour(h, v["kwh"])
            kwh += v["kwh"]
            if r is None:
                kwh_unpriced += v["kwh"]
            else:
                total_eur += r["eur"]
                self._add_cats(by_cat, r["categories"])
            cats = r["categories"] if r else {}
            main = max(cats, key=lambda k: cats[k]["kwh"]) if cats else None
            out.append({"start": h, "local": datetime.fromtimestamp(h, self.tz).strftime("%H:%M"),
                        "kwh": round(v["kwh"], 4), "eur": None if r is None else round(r["eur"], 4),
                        "category": main, "categories": {k: {"kwh": round(c["kwh"], 4), "eur": round(c["eur"], 4),
                                                             "price_eur_kwh": c["price"]} for k, c in cats.items()},
                        "estimated": v["estimated"]})
        return {"hours": out, "energy_eur": round(total_eur, 2), "kwh": round(kwh, 4), "by_category_raw": by_cat,
                "kwh_without_tariff": round(kwh_unpriced, 4), "estimated": any(v["estimated"] for v in hrs.values())}

    def cost_day(self, day: Optional[str]) -> dict:
        pricer = self._pricer()
        if not pricer.configured:
            return self._not_configured()
        d = self._parse_date(day)
        r = self._cost_hours(pricer, *costs.local_range(self.tz, d, d + timedelta(days=1)))
        t = pricer.at(d)
        prices = {k: c["price_eur_kwh"] for k, c in t.categories.items()} if t else None
        return {"configured": True, "date": d.isoformat(), "offer": t.name if t else None,
                "by_category": self._cats_public(r.pop("by_category_raw"), prices), **r,
                "note": "Coût de l'énergie seule (abonnement : voir le mois), sur la base de kWh horaires estimés."}

    def _month(self, pricer: costs.Pricer, y: int, m: int, with_days: bool) -> dict:
        first = datetime(y, m, 1).date()
        nxt = datetime(y + (m == 12), m % 12 + 1, 1).date()
        r = self._cost_hours(pricer, *costs.local_range(self.tz, first, nxt))
        sub = pricer.subscription(y, m)
        res = {"month": f"{y:04d}-{m:02d}", "kwh": r["kwh"], "energy_eur": r["energy_eur"],
               "subscription_eur": sub, "total_eur": round(r["energy_eur"] + (sub or 0), 2),
               "by_category": self._cats_public(r["by_category_raw"]), "_raw": r["by_category_raw"],
               "kwh_without_tariff": r["kwh_without_tariff"], "estimated": r["estimated"]}
        if with_days:
            days: dict[str, dict] = {}
            for h in r["hours"]:
                k = datetime.fromtimestamp(h["start"], self.tz).date().isoformat()
                dd = days.setdefault(k, {"kwh": 0.0, "eur": 0.0, "cats": {}})
                dd["kwh"] += h["kwh"]
                dd["eur"] += h["eur"] or 0
                self._add_cats(dd["cats"], h["categories"])
            res["days"] = [{"date": k, "kwh": round(v["kwh"], 4), "eur": round(v["eur"], 2),
                            "by_category": self._cats_public(v["cats"])} for k, v in sorted(days.items())]
        return res

    def cost_month(self, month: Optional[str]) -> dict:
        pricer = self._pricer()
        if not pricer.configured:
            return self._not_configured()
        try:
            y, m = (int(x) for x in (month or self.now().strftime("%Y-%m")).split("-"))
            datetime(y, m, 1)
        except ValueError:
            raise UserError(400, "Mois attendu : AAAA-MM.") from None
        res = self._month(pricer, y, m, True)
        res.pop("_raw")
        return {"configured": True, **res}

    def cost_year(self, year: Optional[str]) -> dict:
        pricer = self._pricer()
        if not pricer.configured:
            return self._not_configured()
        try:
            y = int(year or self.now().year)
            datetime(y, 1, 1)
        except ValueError:
            raise UserError(400, "Année attendue : AAAA.") from None
        months = [self._month(pricer, y, m, False) for m in range(1, 13)]
        acc: dict = {}
        for x in months:
            for k, v in x.pop("_raw").items():
                self._add_cats(acc, {k: v})
        return {"configured": True, "year": y, "months": months,
                "kwh": round(sum(x["kwh"] for x in months), 4),
                "energy_eur": round(sum(x["energy_eur"] for x in months), 2),
                "subscription_eur": round(sum(x["subscription_eur"] or 0 for x in months), 2),
                "total_eur": round(sum(x["total_eur"] for x in months), 2),
                "by_category": self._cats_public(acc),
                "estimated": any(x["estimated"] for x in months)}

    # --- offres d'électricité (admin) ---
    @staticmethod
    def _tariff_public(r) -> dict:
        data = json.loads(r["categories"])
        return {"id": r["id"], "name": r["name"], "effective_from": r["effective_from"],
                "subscription_month_eur": r["subscription"], "categories": data["categories"],
                "needs_review": bool(data.get("needs_review"))}

    def tariffs(self) -> dict:
        rows = self.db.q("SELECT * FROM tariffs ORDER BY effective_from")
        cur = self._pricer().at(self.now().date())
        return {"configured": bool(rows), "message": None if rows else costs.NOT_CONFIGURED,
                "current_id": cur.id if cur else None, "category_labels": costs.CATEGORY_LABEL,
                "tariffs": [self._tariff_public(r) for r in rows]}

    def save_tariff(self, body: dict, actor: str, tid: Optional[int] = None) -> dict:
        try:
            t = costs.validate_offer(body)
        except ValueError as e:
            raise UserError(400, str(e)) from None
        clash = self.db.one("SELECT id FROM tariffs WHERE effective_from=? AND id<>?", (t["effective_from"], tid or 0))
        if clash:
            raise UserError(409, "Une version d'offre existe déjà à cette date d'effet.")
        cats = json.dumps({"categories": t["categories"], "needs_review": False})
        args = (t["name"], t["effective_from"], t["subscription_month_eur"], cats, self.clock(), actor)
        if tid is None:
            tid = self.db.x("INSERT INTO tariffs(name,effective_from,subscription,default_price,periods,categories,"
                            "created_at,updated_by) VALUES(?,?,?,NULL,'[]',?,?,?)", args)
        elif not self.db.x("UPDATE tariffs SET name=?,effective_from=?,subscription=?,default_price=NULL,periods='[]',"
                           "categories=?,created_at=?,updated_by=? WHERE id=?", args + (tid,)):
            raise UserError(404, "Offre introuvable.")
        LOG.info("Offre « %s » (effet %s) enregistrée par %s", t["name"], t["effective_from"], actor)
        return self._tariff_public(self.db.one("SELECT * FROM tariffs WHERE id=?", (tid,)))

    def delete_tariff(self, tid: int) -> None:
        if not self.db.x("DELETE FROM tariffs WHERE id=?", (tid,)):
            raise UserError(404, "Offre introuvable.")

    # ================= températures (1.2.5) =================
    def _log_temperatures(self, snap: dict) -> None:
        """Enregistre intérieur / extérieur au plus une fois par intervalle, à partir d'une lecture déjà faite."""
        try:
            interval = max(5, int(getattr(self.cfg, "temperature_interval_min", 15))) * 60
            now = self.clock()
            last = self.db.one("SELECT MAX(at) AS m FROM temperatures")
            if last and last["m"] is not None and now - last["m"] < interval - 30:
                return
            eff = self.effective()
            pm = snap.get("plant_mode")
            run = snap.get("hp_on")
            if run is None:
                run = snap.get("heat_request")     # repli : la zone demande de la chaleur
            run = None if run is None else int(bool(run)) if isinstance(run, (bool, int, float)) else None
            self.db.x("INSERT OR REPLACE INTO temperatures(at,indoor,outdoor,setpoint,plant_mode,running) VALUES(?,?,?,?,?,?)",
                      (now, snap.get("measured"), snap.get("outside"), eff.temp if eff else None,
                       pm if isinstance(pm, int) and not isinstance(pm, bool) else None, run))
        except Exception as e:  # noqa: BLE001
            LOG.warning("Relevé de température impossible : %s", e)

    def temperatures(self, since: Optional[str], until: Optional[str]) -> dict:
        a = self._day_bound(since, False)
        b = self._day_bound(until, True)
        rows = self.db.q("SELECT * FROM temperatures WHERE at>=? AND at<? ORDER BY at", (a, b))
        outdoor_ok = any(r["outdoor"] is not None for r in rows)
        return {"timezone": str(self.tz), "interval_min": int(getattr(self.cfg, "temperature_interval_min", 15)),
                "outdoor_available": outdoor_ok,
                "outdoor_status": "disponible" if outdoor_ok else "température extérieure non fournie par la PAC (null)",
                "rows": [{"at": r["at"], "time": datetime.fromtimestamp(r["at"], self.tz).isoformat(timespec="seconds"),
                          "indoor": r["indoor"], "outdoor": r["outdoor"], "setpoint": r["setpoint"],
                          "plant_mode": r["plant_mode"]} for r in rows]}

    def _day_bound(self, day: Optional[str], end: bool) -> float:
        if not day:
            return 4e9 if end else 0.0
        try:
            d = datetime.strptime(day, "%Y-%m-%d").date()
        except ValueError:
            raise UserError(400, "Date attendue : AAAA-MM-JJ.") from None
        if end:
            d = d + timedelta(days=1)
        return datetime.combine(d, datetime.min.time(), self.tz).timestamp()

    # ================= rétention : 10 ans maximum =================
    RETENTION_YEARS = 10

    def purge(self) -> dict:
        """Supprime tout ce qui a plus de 10 ans (consommation, pression, journal, alertes). Quotidien."""
        now = self.now()
        cutoff = datetime.combine(costs.add_years(now.date(), -self.RETENTION_YEARS), now.time(), self.tz).timestamp()
        n = {"energy": self.db.x("DELETE FROM energy WHERE start_utc < ?", (int(cutoff),)),
             "pressure": self.db.x("DELETE FROM pressure WHERE at < ?", (cutoff,)),
             "temperatures": self.db.x("DELETE FROM temperatures WHERE at < ?", (cutoff,)),
             "journal": self.db.x("DELETE FROM journal WHERE executed_at < ?", (cutoff,)),
             "alerts": self.db.x("DELETE FROM alerts WHERE at < ?", (cutoff,))}
        self.db.put("purged_at", self.clock())
        if any(n.values()):
            LOG.info("Purge des données de plus de 10 ans : %s", n)
        return n

    # ================= journal / état =================
    def journal(self, kind: str, planned_at: Optional[float], requested: Optional[float], result: str,
                message: Optional[str], requests: int, *, zone: Optional[int] = None,
                read_desired: Optional[float] = None, read_comfort: Optional[float] = None,
                mode_before: Any = None, mode_after: Any = None, actor: Optional[str] = None) -> None:
        self.db.x("INSERT INTO journal(kind,planned_at,executed_at,zone,requested,read_desired,read_comfort,"
                  "zone_mode_before,zone_mode_after,result,message,requests,actor) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (kind, planned_at, self.clock(), zone, requested, read_desired, read_comfort,
                   mode_before, mode_after, result, message, requests, actor))

    def journal_entries(self, limit: int = 100) -> list[dict]:
        return [dict(r) for r in self.db.q("SELECT * FROM journal ORDER BY id DESC LIMIT ?", (min(limit, 500),))]

    def _power_public(self, snap: Optional[dict], p: dict) -> dict:
        pm = snap.get("plant_mode") if snap else None
        heating, dhw = self.plant_state(pm) if pm is not None else (not p.get("off"), not p.get("dhw_off"))
        if p.get("scope") == "zone" and p.get("off"):
            heating = False
        opts = (snap or {}).get("plant_mode_options") or []
        return {"off": not heating, "heating": heating, "dhw": dhw, "plant_mode": pm,
                "plant_mode_text": PLANT_MODE_TEXT.get(pm) if pm is not None else None,
                "combinations": {f"{'chauffage' if h else 'sans_chauffage'}+{'eau_chaude' if d else 'sans_eau_chaude'}":
                                 (not opts or m in opts) for (h, d), m in PLANT_MODE_FOR.items()},
                "scope": p.get("scope")}

    def _next_change_at(self, configured: bool) -> Optional[float]:
        """Prochain changement de consigne du programme (même pendant un passage en manuel)."""
        if not configured:
            return None
        nxt = engine.next_palier(self.scenarios(), self.settings()["default_temp"], self.now())
        return nxt.at.timestamp() if nxt else None

    def status(self) -> dict:
        configured = self.ariston_configured()
        snap = self.db.get("snapshot")
        eff = self.effective() if configured else None
        o = self.db.get("override")
        p = self.db.get("power", {})
        b = self._breaker()
        s = self.settings()
        if snap:
            snap = dict(snap)
            snap["zone_mode_text"] = ZONE_MODE_TEXT.get(snap.get("zone_mode"), str(snap.get("zone_mode")))
            snap["plant_mode_text"] = PLANT_MODE_TEXT.get(snap.get("plant_mode"), str(snap.get("plant_mode")))
            snap["plant_off_supported"] = (not snap.get("plant_mode_options")) or PLANT_MODE_OFF in snap["plant_mode_options"]
        return {
            "ariston_configured": configured,
            "installation": self.installation_public(),
            "state": snap,
            "pressure_state": self.db.get("pressure_state", "ok"),
            "settings": s,
            "effective": None if eff is None else {
                "temp": eff.temp, "source": eff.source,
                "next_at": eff.next_at.timestamp() if eff.next_at else None, "next_temp": eff.next_temp},
            "override": o,
            "outdoor_available": None if not snap else snap.get("outside") is not None,
            "next_change_at": self._next_change_at(configured),
            "power": self._power_public(snap, p),
            "rate_limit": {"blocked_until": b.blocked_until if b.blocked_until > self.clock() else None},
            "retry": self.db.get("retry"),
            "overlaps": self.overlaps(),
            "server_time": self.clock(),
            "timezone": self.cfg.timezone,
        }
