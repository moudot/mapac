"""API REST (aiohttp) consommée par l'appli Android. Écoute en local ; HTTPS assuré par le reverse proxy."""
from __future__ import annotations

import contextvars
import ipaddress
import json
import logging
from typing import Awaitable, Callable, Optional

from aiohttp import web

from . import __version__
from .accounts import AccessError, Accounts, User
from .controller import Controller, EnergyRefreshLimited, UserError

LOG = logging.getLogger("mapac.web")
Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]

_CTX: contextvars.ContextVar[dict] = contextvars.ContextVar("mapac_ctx")

PUBLIC = {("GET", "/api/v1/health"), ("POST", "/api/v1/pair")}
DEVICE_ONLY = {("POST", "/api/v1/auth/login")}
ALLOWED_WHEN_MUST_CHANGE = {("GET", "/api/v1/auth/me"), ("POST", "/api/v1/auth/password"),
                            ("POST", "/api/v1/auth/logout")}


def _json(data, status: int = 200) -> web.Response:
    return web.json_response(data, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False))


def _err(status: int, message: str) -> web.Response:
    return _json({"error": message}, status)


class Api:
    def __init__(self, ctl: Controller, accounts: Accounts, trust_proxy: bool = True,
                 trusted_proxies: Optional[list] = None):
        self.ctl = ctl
        self.acc = accounts
        self.trust_proxy = trust_proxy
        self.trusted = [ipaddress.ip_network(n, strict=False) for n in (trusted_proxies or ["127.0.0.1", "::1"])]

    def _is_trusted(self, ip: str) -> bool:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            return False
        if a.version == 6 and a.ipv4_mapped:
            a = a.ipv4_mapped
        return any(a in n for n in self.trusted if n.version == a.version)

    # ---------- infrastructure ----------
    def client_ip(self, req: web.Request) -> str:
        """IP du client. X-Forwarded-For n'est lu que si la connexion vient d'un proxy de confiance
        (option trusted_proxies) ; on remonte la chaîne depuis la droite en sautant les proxys de confiance."""
        remote = req.remote or "?"
        if not (self.trust_proxy and self._is_trusted(remote)):
            return remote
        chain = [x.strip() for x in req.headers.get("X-Forwarded-For", "").split(",") if x.strip()]
        for ip in reversed(chain):
            if not self._is_trusted(ip):
                return ip
        return chain[0] if chain else remote

    @web.middleware
    async def middleware(self, req: web.Request, handler: Handler) -> web.StreamResponse:
        key = (req.method, req.match_info.route.resource.canonical if req.match_info.route.resource else req.path)
        ctx: dict = {}
        _CTX.set(ctx)
        try:
            if key not in PUBLIC:
                dev = req.headers.get("X-Device-Id", "")
                if not self.acc.check_device(dev, req.headers.get("X-Device-Secret", "")):
                    return _err(401, "Appareil non appairé ou révoqué.")
                ctx["device_id"] = dev
                if key not in DEVICE_ONLY:
                    auth = req.headers.get("Authorization", "")
                    token = auth[7:] if auth.startswith("Bearer ") else ""
                    user = self.acc.session_user(token, dev)
                    if user is None:
                        return _err(401, "Session expirée : reconnecte-toi.")
                    if user.must_change and key not in ALLOWED_WHEN_MUST_CHANGE:
                        return _err(403, "Change d'abord ton mot de passe.")
                    ctx["user"], ctx["token"] = user, token
            return await handler(req)
        except (AccessError, UserError) as e:
            return _err(e.status, e.message)
        except web.HTTPException:
            raise
        except json.JSONDecodeError:
            return _err(400, "JSON invalide.")
        except Exception:  # noqa: BLE001
            LOG.exception("Erreur interne sur %s %s", req.method, key[1])
            return _err(500, "Erreur interne du serveur.")

    @staticmethod
    async def body(req: web.Request) -> dict:
        if not req.can_read_body:
            return {}
        data = await req.json()
        if not isinstance(data, dict):
            raise UserError(400, "Objet JSON attendu.")
        return data

    @staticmethod
    def user(req: web.Request) -> User:
        return _CTX.get()["user"]

    @staticmethod
    def need(req: web.Request, *roles: str) -> User:
        u: User = _CTX.get()["user"]
        if u.role not in roles:
            raise AccessError(403, "Accès réservé : " + " / ".join(roles))
        return u

    # ---------- appairage et comptes ----------
    async def health(self, req):
        return _json({"ok": True, "app": "mapac", "version": __version__})

    async def pair(self, req):
        b = await self.body(req)
        dev, secret = self.acc.pair(str(b.get("token", "")), str(b.get("device_name", "")), self.client_ip(req))
        return _json({"device_id": dev, "device_secret": secret}, 201)

    async def login(self, req):
        b = await self.body(req)
        token, expires, user = self.acc.login(_CTX.get()["device_id"], str(b.get("username", "")),
                                              str(b.get("password", "")), self.client_ip(req))
        return _json({"token": token, "expires_at": expires, "user": user.public()})

    async def me(self, req):
        return _json({"user": self.user(req).public()})

    async def logout(self, req):
        self.acc.logout(_CTX.get()["token"])
        return _json({"ok": True})

    async def password(self, req):
        b = await self.body(req)
        self.acc.change_password(self.user(req), str(b.get("old_password", "")), str(b.get("new_password", "")), _CTX.get()["token"])
        return _json({"ok": True})

    async def users(self, req):
        self.need(req, "superadmin", "admin")
        return _json({"users": self.acc.users()})

    async def create_user(self, req):
        actor = self.need(req, "superadmin", "admin")
        b = await self.body(req)
        return _json({"user": self.acc.create_user(actor, b.get("username", ""), b.get("password", ""), b.get("role", "user"))}, 201)

    async def update_user(self, req):
        actor = self.need(req, "superadmin", "admin")
        b = await self.body(req)
        return _json({"user": self.acc.update_user(actor, int(req.match_info["uid"]), role=b.get("role"),
                                                   disabled=b.get("disabled"), password=b.get("password"))})

    async def delete_user(self, req):
        actor = self.need(req, "superadmin", "admin")
        self.acc.delete_user(actor, int(req.match_info["uid"]))
        return _json({"ok": True})

    async def devices(self, req):
        self.need(req, "superadmin")
        devs = self.acc.devices()
        for d in devs:
            d["current"] = d["id"] == _CTX.get()["device_id"]
        return _json({"devices": devs})

    async def update_device(self, req):
        self.need(req, "superadmin")
        b = await self.body(req)
        did = req.match_info["did"]
        if "name" in b:
            self.acc.rename_device(did, str(b["name"]))
        if b.get("revoked"):
            self.acc.revoke_device(did)
        return _json({"ok": True})

    async def delete_device(self, req):
        self.need(req, "superadmin")
        self.acc.delete_device(req.match_info["did"])
        return _json({"ok": True})

    # ---------- compte Ariston (super admin) ----------
    async def ariston_get(self, req):
        self.need(req, "superadmin")
        return _json(self.ctl.ariston_status())

    async def ariston_put(self, req):
        self.need(req, "superadmin")
        b = await self.body(req)
        return _json(await self.ctl.connect_ariston(str(b.get("username", "")), str(b.get("password", ""))))

    async def ariston_test(self, req):
        self.need(req, "superadmin")
        return _json(await self.ctl.test_ariston())

    async def ariston_delete(self, req):
        self.need(req, "superadmin")
        self.ctl.disconnect_ariston()
        return _json(self.ctl.ariston_status())

    async def installation(self, req):
        self.need(req, "superadmin")
        b = await self.body(req)
        zone = b.get("zone")
        return _json({"installation": await self.ctl.select_installation(str(b.get("gw", "")), int(zone) if zone is not None else None)})

    # ---------- pilotage ----------
    async def status(self, req):
        return _json(self.ctl.status())

    async def refresh(self, req):
        return _json(await self.ctl.refresh(force=False))

    async def scenarios(self, req):
        return _json({"scenarios": [self.ctl.scenario_public(s) for s in self.ctl.scenarios()],
                      "overlaps": self.ctl.overlaps(), "default_temp": self.ctl.settings()["default_temp"]})

    async def scenario_create(self, req):
        return _json(self.ctl.save_scenario(await self.body(req)), 201)

    async def scenario_update(self, req):
        return _json(self.ctl.save_scenario(await self.body(req), int(req.match_info["sid"])))

    async def scenario_delete(self, req):
        self.ctl.delete_scenario(int(req.match_info["sid"]))
        return _json({"ok": True, "overlaps": self.ctl.overlaps()})

    async def settings_get(self, req):
        return _json(self.ctl.settings())

    async def settings_put(self, req):
        admin = self.user(req).role in ("superadmin", "admin")
        return _json(self.ctl.update_settings(await self.body(req), admin))

    async def manual(self, req):
        b = await self.body(req)
        return _json(await self.ctl.manual(b.get("temp"), b.get("until", "next"), self.user(req).username))

    async def resume(self, req):
        return _json(await self.ctl.resume(self.user(req).username))

    async def power(self, req):
        b = await self.body(req)
        who = self.user(req).username
        if "heating" in b or "dhw" in b:
            h, d = b.get("heating"), b.get("dhw")
            if (h is not None and not isinstance(h, bool)) or (d is not None and not isinstance(d, bool)):
                raise UserError(400, "heating et dhw : true ou false.")
            return _json(await self.ctl.set_power(h, d, who))
        return _json(await self.ctl.power(bool(b.get("on")), str(b.get("scope", "zone")), who))

    async def scenario_duplicate(self, req):
        return _json(self.ctl.duplicate_scenario(int(req.match_info["sid"])), 201)

    async def journal(self, req):
        return _json({"entries": self.ctl.journal_entries(int(req.query.get("limit", "100")))})

    async def alerts(self, req):
        return _json({"alerts": self.ctl.alerts(int(req.query.get("after_id", "0")))})

    async def pressure(self, req):
        return _json({"points": self.ctl.pressure_history(int(req.query.get("hours", "48")))})

    async def energy(self, req):
        day = req.query.get("date") or self.ctl.now().strftime("%Y-%m-%d")
        return _json(self.ctl.energy_day(day))


    async def temperatures(self, req):
        self.user(req)
        return _json(self.ctl.temperatures(req.query.get("since"), req.query.get("until")))

    # ---------- électricité, coûts, tarifs ----------
    async def energy_refresh(self, req):
        self.user(req)
        try:
            return _json(await self.ctl.refresh_energy())
        except EnergyRefreshLimited as e:
            r = _json({"error": f"Relevé déjà demandé récemment : réessaie dans {e.retry_after} s.",
                       "retry_after": e.retry_after}, 429)
            r.headers["Retry-After"] = str(e.retry_after)
            return r

    async def electricity(self, req):
        return _json(self.ctl.electricity_day(req.query.get("date")))

    async def cost_day(self, req):
        return _json(self.ctl.cost_day(req.query.get("date")))

    async def cost_month(self, req):
        return _json(self.ctl.cost_month(req.query.get("month")))

    async def cost_year(self, req):
        return _json(self.ctl.cost_year(req.query.get("year")))

    async def tariffs(self, req):
        return _json(self.ctl.tariffs())

    async def tariff_create(self, req):
        actor = self.need(req, "superadmin", "admin")
        return _json({"tariff": self.ctl.save_tariff(await self.body(req), actor.username)}, 201)

    async def tariff_update(self, req):
        actor = self.need(req, "superadmin", "admin")
        return _json({"tariff": self.ctl.save_tariff(await self.body(req), actor.username, int(req.match_info["tid"]))})

    async def tariff_delete(self, req):
        self.need(req, "superadmin", "admin")
        self.ctl.delete_tariff(int(req.match_info["tid"]))
        return _json({"ok": True})


def make_app(ctl: Controller, accounts: Accounts, trust_proxy: bool = True,
             trusted_proxies: Optional[list] = None) -> web.Application:
    api = Api(ctl, accounts, trust_proxy, trusted_proxies)
    app = web.Application(middlewares=[api.middleware], client_max_size=64 * 1024)
    r = app.router
    p = "/api/v1"
    r.add_get(f"{p}/health", api.health)
    r.add_post(f"{p}/pair", api.pair)
    r.add_post(f"{p}/auth/login", api.login)
    r.add_get(f"{p}/auth/me", api.me)
    r.add_post(f"{p}/auth/logout", api.logout)
    r.add_post(f"{p}/auth/password", api.password)
    r.add_get(f"{p}/admin/users", api.users)
    r.add_post(f"{p}/admin/users", api.create_user)
    r.add_patch(f"{p}/admin/users/{{uid:\\d+}}", api.update_user)
    r.add_delete(f"{p}/admin/users/{{uid:\\d+}}", api.delete_user)
    r.add_get(f"{p}/admin/devices", api.devices)
    r.add_patch(f"{p}/admin/devices/{{did}}", api.update_device)
    r.add_delete(f"{p}/admin/devices/{{did}}", api.delete_device)
    r.add_get(f"{p}/admin/ariston", api.ariston_get)
    r.add_put(f"{p}/admin/ariston", api.ariston_put)
    r.add_post(f"{p}/admin/ariston/test", api.ariston_test)
    r.add_delete(f"{p}/admin/ariston", api.ariston_delete)
    r.add_put(f"{p}/admin/installation", api.installation)
    r.add_get(f"{p}/status", api.status)
    r.add_post(f"{p}/refresh", api.refresh)
    r.add_get(f"{p}/scenarios", api.scenarios)
    r.add_post(f"{p}/scenarios", api.scenario_create)
    r.add_put(f"{p}/scenarios/{{sid:\\d+}}", api.scenario_update)
    r.add_delete(f"{p}/scenarios/{{sid:\\d+}}", api.scenario_delete)
    r.add_post(f"{p}/scenarios/{{sid:\\d+}}/duplicate", api.scenario_duplicate)
    r.add_get(f"{p}/settings", api.settings_get)
    r.add_put(f"{p}/settings", api.settings_put)
    r.add_post(f"{p}/manual", api.manual)
    r.add_post(f"{p}/resume", api.resume)
    r.add_post(f"{p}/power", api.power)
    r.add_get(f"{p}/journal", api.journal)
    r.add_get(f"{p}/alerts", api.alerts)
    r.add_get(f"{p}/pressure", api.pressure)
    r.add_get(f"{p}/temperatures", api.temperatures)
    r.add_get(f"{p}/energy", api.energy)
    r.add_post(f"{p}/energy/refresh", api.energy_refresh)
    r.add_get(f"{p}/electricity/hourly", api.electricity)
    r.add_get(f"{p}/cost/day", api.cost_day)
    r.add_get(f"{p}/cost/month", api.cost_month)
    r.add_get(f"{p}/cost/year", api.cost_year)
    r.add_get(f"{p}/tariffs", api.tariffs)
    r.add_post(f"{p}/admin/tariffs", api.tariff_create)
    r.add_put(f"{p}/admin/tariffs/{{tid:\\d+}}", api.tariff_update)
    r.add_delete(f"{p}/admin/tariffs/{{tid:\\d+}}", api.tariff_delete)
    return app
