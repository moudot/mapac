import json
import os
import stat

from aiohttp.test_utils import TestClient, TestServer

from fake_ariston import FakeAriston
from helpers import SEMAINE, make
from mapac_server import admin as admin_cli
from mapac_server.web import make_app

STRONG = "Nouveau-Mot2passe!"


class Ctx:
    async def __aenter__(self):
        return self

    async def setup(self, tmp_path, with_fake=True):
        self.fake = await FakeAriston().start() if with_fake else None
        self.ctl, self.clock, self.acc = make(tmp_path, self.fake)
        self.token, self.admin_user, self.admin_pw = self.acc.init()
        self.http = TestClient(TestServer(make_app(self.ctl, self.acc)))
        await self.http.start_server()
        return self

    async def close(self):
        await self.http.close()
        if self.fake:
            await self.fake.close()

    async def pair(self, name="Pixel de test"):
        r = await self.http.post("/api/v1/pair", json={"token": self.token, "device_name": name})
        assert r.status == 201, await r.text()
        d = await r.json()
        return {"X-Device-Id": d["device_id"], "X-Device-Secret": d["device_secret"]}

    async def login(self, dev, user, pw):
        r = await self.http.post("/api/v1/auth/login", json={"username": user, "password": pw}, headers=dev)
        body = await r.json()
        return r.status, body

    async def session(self, dev, user, pw, new_pw=STRONG):
        st, b = await self.login(dev, user, pw)
        assert st == 200, b
        h = dict(dev, Authorization="Bearer " + b["token"])
        if b["user"]["must_change_password"]:
            r = await self.http.post("/api/v1/auth/password", json={"old_password": pw, "new_password": new_pw}, headers=h)
            assert r.status == 200, await r.text()
        return h


def test_full_flow_pairing_login_forced_password_change(run, tmp_path):
    async def go():
        c = await Ctx().setup(tmp_path)
        try:
            assert (await c.http.get("/api/v1/health")).status == 200
            assert (await c.http.get("/api/v1/status")).status == 401  # pas d'appareil
            r = await c.http.post("/api/v1/pair", json={"token": "faux", "device_name": "x"})
            assert r.status == 403
            dev = await c.pair()
            assert (await c.http.get("/api/v1/status", headers=dev)).status == 401  # pas de session
            st, b = await c.login(dev, c.admin_user, c.admin_pw)
            assert st == 200 and b["user"]["role"] == "superadmin" and b["user"]["must_change_password"]
            h = dict(dev, Authorization="Bearer " + b["token"])
            r = await c.http.get("/api/v1/status", headers=h)
            assert r.status == 403 and "mot de passe" in (await r.json())["error"]
            r = await c.http.post("/api/v1/auth/password", json={"old_password": c.admin_pw, "new_password": "court"}, headers=h)
            assert r.status == 400
            r = await c.http.post("/api/v1/auth/password", json={"old_password": c.admin_pw, "new_password": STRONG}, headers=h)
            assert r.status == 200
            r = await c.http.get("/api/v1/status", headers=h)
            body = await r.json()
            assert r.status == 200 and body["ariston_configured"] is False
            # session liée à l'appareil
            dev2 = await c.pair("Tablette")
            r = await c.http.get("/api/v1/status", headers=dict(dev2, Authorization=h["Authorization"]))
            assert r.status == 401
        finally:
            await c.close()
    run(go())


def test_pairing_attempts_are_limited(run, tmp_path):
    async def go():
        c = await Ctx().setup(tmp_path, with_fake=False)
        try:
            for _ in range(5):
                r = await c.http.post("/api/v1/pair", json={"token": "x" * 43})
                assert r.status == 403
            r = await c.http.post("/api/v1/pair", json={"token": c.token})
            assert r.status == 429  # même le bon jeton est refusé pendant le blocage
        finally:
            await c.close()
    run(go())


def test_login_attempts_are_limited(run, tmp_path):
    async def go():
        c = await Ctx().setup(tmp_path, with_fake=False)
        try:
            dev = await c.pair()
            for _ in range(5):
                st, _ = await c.login(dev, c.admin_user, "mauvais")
                assert st == 401
            st, b = await c.login(dev, c.admin_user, c.admin_pw)
            assert st == 429
            c.clock.t += 16 * 60
            st, b = await c.login(dev, c.admin_user, c.admin_pw)
            assert st == 200
            st, _ = await c.login(dev, "inconnu", "x")
            assert st == 401
        finally:
            await c.close()
    run(go())


def test_ariston_account_admin_only_and_never_returned(run, tmp_path):
    async def go():
        c = await Ctx().setup(tmp_path)
        try:
            dev = await c.pair()
            h = await c.session(dev, c.admin_user, c.admin_pw)
            r = await c.http.put("/api/v1/admin/ariston", json={"username": c.fake.usr, "password": c.fake.pwd}, headers=h)
            text = await r.text()
            assert r.status == 200, text
            assert c.fake.pwd not in text and c.fake.usr not in text
            body = json.loads(text)
            assert body["configured"] and body["installation"]["zones"][0]["name"] == "Séjour"
            for path in ("/api/v1/admin/ariston", "/api/v1/status", "/api/v1/settings", "/api/v1/journal"):
                t = await (await c.http.get(path, headers=h)).text()
                assert c.fake.pwd not in t and c.fake.usr not in t
            # utilisateur simple : pas d'accès admin
            r = await c.http.post("/api/v1/admin/users", json={"username": "julie", "password": "Initial-Pass9!", "role": "user"}, headers=h)
            assert r.status == 201
            hu = await c.session(dev, "julie", "Initial-Pass9!")
            for method, path in (("GET", "/api/v1/admin/ariston"), ("GET", "/api/v1/admin/users"),
                                 ("GET", "/api/v1/admin/devices"), ("DELETE", "/api/v1/admin/ariston")):
                r = await c.http.request(method, path, headers=hu)
                assert r.status == 403, path
            # … mais pilote le chauffage
            r = await c.http.post("/api/v1/scenarios", json=SEMAINE, headers=hu)
            assert r.status == 201
            r = await c.http.post("/api/v1/manual", json={"temp": 21.5, "until": "resume"}, headers=hu)
            assert r.status == 200 and c.fake.values[("ZoneComfortTemp", 1)] == 21.5
            r = await c.http.put("/api/v1/settings", json={"pressure_min": 0.5}, headers=hu)
            assert r.status == 403
            r = await c.http.put("/api/v1/settings", json={"default_temp": 16.5}, headers=hu)
            assert r.status == 200
            r = await c.http.post("/api/v1/power", json={"heating": False}, headers=hu)
            assert r.status == 200 and (await r.json())["power"]["off"] is True
            r = await c.http.post("/api/v1/power", json={"dhw": "oui"}, headers=hu)
            assert r.status == 400
            # déconnexion du compte Ariston
            r = await c.http.delete("/api/v1/admin/ariston", headers=h)
            assert (await r.json())["configured"] is False
            r = await c.http.post("/api/v1/manual", json={"temp": 20, "until": "next"}, headers=hu)
            assert r.status == 409
        finally:
            await c.close()
    run(go())


def test_user_management_rules_and_device_revocation(run, tmp_path):
    async def go():
        c = await Ctx().setup(tmp_path, with_fake=False)
        try:
            dev = await c.pair()
            h = await c.session(dev, c.admin_user, c.admin_pw)
            r = await c.http.post("/api/v1/admin/users", json={"username": "paul", "password": "Admin-Pass-123", "role": "admin"}, headers=h)
            paul = (await r.json())["user"]
            r = await c.http.post("/api/v1/admin/users", json={"username": "x", "password": "faible", "role": "user"}, headers=h)
            assert r.status == 400
            r = await c.http.post("/api/v1/admin/users", json={"username": "boss", "password": "Admin-Pass-123", "role": "superadmin"}, headers=h)
            assert r.status == 403  # super admin unique
            dev2 = await c.pair("Téléphone de Paul")
            hp = await c.session(dev2, "paul", "Admin-Pass-123")
            users = (await (await c.http.get("/api/v1/admin/users", headers=hp)).json())["users"]
            sa = next(u for u in users if u["role"] == "superadmin")
            assert (await c.http.patch(f"/api/v1/admin/users/{sa['id']}", json={"disabled": True}, headers=hp)).status == 403
            assert (await c.http.delete(f"/api/v1/admin/users/{sa['id']}", headers=hp)).status == 403
            r = await c.http.post("/api/v1/admin/users", json={"username": "lea", "password": "User-Pass-1234", "role": "admin"}, headers=hp)
            assert r.status == 403  # un admin ne crée que des utilisateurs
            r = await c.http.post("/api/v1/admin/users", json={"username": "lea", "password": "User-Pass-1234", "role": "user"}, headers=hp)
            assert r.status == 201
            assert (await c.http.get("/api/v1/admin/devices", headers=hp)).status == 403
            # désactivation : sessions révoquées
            r = await c.http.patch(f"/api/v1/admin/users/{paul['id']}", json={"disabled": True}, headers=h)
            assert r.status == 200
            assert (await c.http.get("/api/v1/status", headers=hp)).status == 401
            # révocation d'appareil par le super admin
            devs = (await (await c.http.get("/api/v1/admin/devices", headers=h)).json())["devices"]
            other = next(d for d in devs if not d["current"])
            assert (await c.http.patch(f"/api/v1/admin/devices/{other['id']}", json={"revoked": True}, headers=h)).status == 200
            st, _ = await c.login(dev2, "lea", "User-Pass-1234")
            assert st == 401
            # rotation du jeton : tous les appareils révoqués
            c.acc.rotate_pairing_token()
            assert (await c.http.get("/api/v1/status", headers=h)).status == 401
        finally:
            await c.close()
    run(go())


def test_scenarios_validation_and_overlaps(run, tmp_path):
    async def go():
        c = await Ctx().setup(tmp_path, with_fake=False)
        try:
            dev = await c.pair()
            h = await c.session(dev, c.admin_user, c.admin_pw)
            r = await c.http.post("/api/v1/scenarios", json={"name": "", "days": [], "plages": []}, headers=h)
            assert r.status == 400
            await c.http.post("/api/v1/scenarios", json=SEMAINE, headers=h)
            r = await c.http.post("/api/v1/scenarios", json={"name": "Télétravail", "days": [1],
                                                             "plages": [{"start": 450, "end": 540, "temp": 21.5}]}, headers=h)
            body = await r.json()
            assert r.status == 201 and len(body["overlaps"]) == 1 and "lundi 07:30–08:00" in body["overlaps"][0]["text"]
            sid = body["scenario"]["id"]
            r = await c.http.put(f"/api/v1/scenarios/{sid}", json=dict(body["scenario"], enabled=False), headers=h)
            assert (await r.json())["overlaps"] == []
            lst = await (await c.http.get("/api/v1/scenarios", headers=h)).json()
            assert len(lst["scenarios"]) == 2 and lst["default_temp"] == 17.0
            assert (await c.http.delete(f"/api/v1/scenarios/{sid}", headers=h)).status == 200
        finally:
            await c.close()
    run(go())


def test_admin_cli_init_writes_root_only_file(tmp_path, capsys, monkeypatch):
    conf = tmp_path / "mapac.conf"
    conf.write_text(f"[server]\ndata_dir = {tmp_path / 'data'}\n")
    out = tmp_path / "etc" / "premiers-identifiants.txt"
    monkeypatch.setattr(admin_cli, "CRED_FILE", str(out))
    assert admin_cli.main(["--config", str(conf), "init"]) == 0
    printed = capsys.readouterr().out
    assert "Jeton d'appairage" in printed and "superadmin" in printed
    assert stat.S_IMODE(os.stat(out).st_mode) == 0o600
    token = next(l.split(": ", 1)[1] for l in out.read_text().splitlines() if l.startswith("Jeton"))
    assert len(token) >= 43  # 256 bits en base64url
    db = (tmp_path / "data" / "mapac.db").read_bytes()
    assert token.encode() not in db  # stocké haché
    assert admin_cli.main(["--config", str(conf), "init"]) == 0
    assert "Déjà initialisé" in capsys.readouterr().out
    assert admin_cli.main(["--config", str(conf), "rotate-pairing-token"]) == 0
    assert admin_cli.main(["--config", str(conf), "reset-superadmin"]) == 0
    assert "Mot de passe" in out.read_text()


def test_tariffs_and_cost_endpoints(run, tmp_path):
    tarif = {"name": "Offre fictive", "effective_from": "2026-01-01",
             "categories": {"pleines": {"price_eur_kwh": 0.2}}}

    async def go():
        c = await Ctx().setup(tmp_path, with_fake=False)
        try:
            dev = await c.pair()
            h = await c.session(dev, c.admin_user, c.admin_pw)
            r = await c.http.get("/api/v1/cost/month?month=2026-12", headers=h)
            assert await r.json() == {"configured": False, "message": "tarif non configuré"}
            await c.http.post("/api/v1/admin/users", json={"username": "julie", "password": "Initial-Pass9!", "role": "user"}, headers=h)
            hu = await c.session(dev, "julie", "Initial-Pass9!")
            assert (await c.http.post("/api/v1/admin/tariffs", json=tarif, headers=hu)).status == 403
            r = await c.http.post("/api/v1/admin/tariffs", json=tarif, headers=h)
            assert r.status == 201
            tid = (await r.json())["tariff"]["id"]
            r = await c.http.post("/api/v1/admin/tariffs", json=dict(tarif, categories={}), headers=h)
            assert r.status == 400
            t = await (await c.http.get("/api/v1/tariffs", headers=hu)).json()
            assert t["configured"] and t["current_id"] == tid
            c.ctl.db.x("INSERT INTO energy VALUES(20, ?, 2, 1.0)", (int(c.clock()) // 7200 * 7200,))
            for path in ("/api/v1/electricity/hourly", "/api/v1/cost/day", "/api/v1/cost/month", "/api/v1/cost/year?year=2026"):
                r = await c.http.get(path, headers=hu)
                assert r.status == 200, path
            y = await (await c.http.get("/api/v1/cost/year?year=2026", headers=hu)).json()
            assert y["energy_eur"] == 0.2 and len(y["months"]) == 12
            assert (await c.http.get("/api/v1/cost/month?month=13-2026", headers=hu)).status == 400
            assert (await c.http.put(f"/api/v1/admin/tariffs/{tid}", json=dict(tarif, name="Renommé"), headers=h)).status == 200
            assert (await c.http.delete(f"/api/v1/admin/tariffs/{tid}", headers=h)).status == 200
        finally:
            await c.close()
    run(go())


def test_trusted_proxies_and_scenario_days(run, tmp_path):
    from mapac_server.web import Api

    class Req:
        def __init__(self, remote, xff=None):
            self.remote, self.headers = remote, ({"X-Forwarded-For": xff} if xff else {})

    api = Api(None, None, True, ["192.168.1.10", "::1", "127.0.0.1"])
    assert api.client_ip(Req("192.168.1.10", "203.0.113.7")) == "203.0.113.7"          # proxy distant de confiance
    assert api.client_ip(Req("192.168.1.10", "1.1.1.1, 203.0.113.7")) == "203.0.113.7"  # on ne croit que le dernier saut
    assert api.client_ip(Req("192.168.1.99", "203.0.113.7")) == "192.168.1.99"          # en-tête ignoré
    assert api.client_ip(Req("::ffff:192.168.1.10", "203.0.113.8")) == "203.0.113.8"
    assert Api(None, None, True, None).client_ip(Req("127.0.0.1", "10.0.0.5")) == "10.0.0.5"  # défaut : 127.0.0.1

    async def go():
        c = await Ctx().setup(tmp_path, with_fake=False)
        try:
            dev = await c.pair()
            h = await c.session(dev, c.admin_user, c.admin_pw)
            sched = {"1": [{"start": 390, "end": 480, "temp": 20.0}],
                     "6": [{"start": 480, "end": 600, "temp": 21.0}, {"start": 1080, "end": 1320, "temp": 20.5}],
                     "7": [{"start": 540, "end": 660, "temp": 21.5}]}
            r = await c.http.post("/api/v1/scenarios", json={"name": "Par jour", "schedule": sched}, headers=h)
            body = await r.json()
            assert r.status == 201, body
            sc = body["scenario"]
            assert sc["days"] == [1, 6, 7] and len(sc["schedule"]["6"]) == 2 and sc["schedule"]["7"][0]["temp"] == 21.5
            r = await c.http.post("/api/v1/scenarios", json={"name": "X", "schedule": {"6": [{"start": 480, "end": 600, "temp": 20},
                                                                                         {"start": 540, "end": 700, "temp": 20}]}}, headers=h)
            assert r.status == 400 and "chevauchent" in (await r.json())["error"]
            r = await c.http.post(f"/api/v1/scenarios/{sc['id']}/duplicate", headers=h)
            dup = (await r.json())["scenario"]
            assert r.status == 201 and dup["name"] == "Par jour (copie)" and dup["enabled"] is False and dup["schedule"] == sc["schedule"]
            st = await (await c.http.get("/api/v1/scenarios", headers=h)).json()
            assert len(st["scenarios"]) == 2 and st["overlaps"] == []
        finally:
            await c.close()
    run(go())


def test_energy_refresh_now_and_five_minute_limit(run, tmp_path):
    async def go():
        c = await Ctx().setup(tmp_path)
        try:
            c.fake.consumption = [{"k": 1, "p": 1, "v": [0.5] * 23 + [0.2]}, {"k": 20, "p": 1, "v": [0.3] * 24}]
            dev = await c.pair()
            h = await c.session(dev, c.admin_user, c.admin_pw)
            assert (await c.http.post("/api/v1/energy/refresh", headers=h)).status == 409   # Ariston pas encore configuré
            assert (await c.http.put("/api/v1/admin/ariston", json={"username": c.fake.usr, "password": c.fake.pwd}, headers=h)).status in (200, 201)
            r = await c.http.post("/api/v1/energy/refresh", headers=h)
            assert r.status == 200, await r.text()
            d = await r.json()
            assert d["stored"] == 48 and d["fetched_at"] is not None
            assert c.ctl.db.get("energy_fetched_at") == d["fetched_at"]
            c.clock.t += 100
            r = await c.http.post("/api/v1/energy/refresh", headers=h)
            assert r.status == 429 and 195 <= (await r.json())["retry_after"] <= 200 and r.headers["Retry-After"]
            c.clock.t += 200
            c.fake.forced.append((500, '{"error":"boom"}', {}))
            r = await c.http.post("/api/v1/energy/refresh", headers=h)
            assert r.status == 502 and "Relevé impossible" in (await r.json())["error"]
            assert c.fake.pwd not in await r.text()
            assert (await c.http.post("/api/v1/energy/refresh")).status == 401          # sans session ni appareil
        finally:
            await c.close()
    run(go())
