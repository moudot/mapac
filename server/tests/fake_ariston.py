"""Faux cloud Ariston NET (aiohttp) : réponses calquées sur python-ariston-api (tests/test_galevo_device.py)."""
from __future__ import annotations

import json
from aiohttp import web
from aiohttp.test_utils import TestServer

GW = "F0AD4E0A1B2C"
PLANT_MODES = [0, 1, 2, 3, 4, 5, 6]
ZONE_MODES = [0, 1, 2, 3]


class FakeAriston:
    def __init__(self, usr="utilisateur@example.org", pwd="S3cret-Ariston!"):
        self.usr, self.pwd = usr, pwd
        self.tokens: set[str] = set()
        self.n_tokens = 0
        self.calls: list[tuple[str, str, object]] = []
        self.forced: list[tuple[int, str, dict]] = []  # (status, body, headers) servis avant traitement
        self.apply_writes = True        # False : la PAC ignore la consigne (simule le piège)
        self.values = {
            ("PlantMode", 0): 1, ("HeatingCircuitPressure", 0): 1.6, ("OutsideTemp", 0): 6.5,
            ("DhwTemp", 0): 48.0, ("DhwMode", 0): 1, ("Holiday", 0): False,
            ("ZoneMeasuredTemp", 1): 19.4, ("ZoneDesiredTemp", 1): 19.0, ("ZoneComfortTemp", 1): 19.0,
            ("ZoneEconomyTemp", 1): 16.0, ("ZoneMode", 1): 3, ("ZoneHeatRequest", 1): True,
        }
        self.values[("DhwStorageTemperature", 0)] = 51.5   # ballon mesuré (max 99 = sonde présente)
        self.plant_options = list(PLANT_MODES)      # options proposées par l'installation
        self.consumption = []
        self.server: TestServer | None = None

    @property
    def url(self) -> str:
        return str(self.server.make_url("/api/v2/"))

    def count(self, path_part: str) -> int:
        return sum(1 for _, p, _ in self.calls if path_part in p)

    async def start(self):
        app = web.Application()
        app.router.add_route("*", "/api/v2/{tail:.*}", self.handle)
        self.server = TestServer(app)
        await self.server.start_server()
        return self

    async def close(self):
        await self.server.close()

    def _item(self, iid, zn):
        v = self.values.get((iid, zn))
        row = {"id": iid, "zone": zn, "value": v, "min": 0, "max": 99, "step": 0.5, "decimals": 1, "unit": "°C"}
        if iid == "PlantMode":
            names = ["SUMMER", "WINTER", "HEATING_ONLY", "COOLING", "COOLING_ONLY", "OFF", "HOLIDAY"]
            row.update(options=self.plant_options, optTexts=[names[o] for o in self.plant_options])
        if iid == "ZoneMode":
            row.update(options=ZONE_MODES, optTexts=["OFF", "MANUAL_NIGHT", "MANUAL", "TIME_PROGRAM"])
        if iid in ("PlantMode", "ZoneMode", "DhwMode"):
            # la vraie API Ariston renvoie les énumérations en flottants (2.0) : le simulateur aussi
            row["value"] = None if v is None else float(v)
            if "options" in row:
                row["options"] = [float(o) for o in row["options"]]
        if iid == "ZoneComfortTemp":
            row.update(min=10, max=30)
        if iid == "HeatingCircuitPressure":
            row.update(unit="bar")
        return row

    async def handle(self, req: web.Request):
        path = req.match_info["tail"] + (("?" + req.query_string) if req.query_string else "")
        body = await req.json() if req.can_read_body else None
        self.calls.append((req.method, path, body))
        if self.forced:
            status, text, headers = self.forced.pop(0)
            return web.Response(status=status, text=text, headers=headers)
        if path == "accounts/login":
            if body.get("usr") == self.usr and body.get("pwd") == self.pwd:
                self.n_tokens += 1
                tok = f"tok{self.n_tokens:04d}abcdef"
                self.tokens.add(tok)
                return web.json_response({"token": tok, "act": {}})
            return web.Response(status=403, text="wrong")
        if req.headers.get("ar.authToken") not in self.tokens:
            return web.Response(status=405, text="")
        if path == "remote/plants":
            return web.json_response([{"gw": GW, "sys": 3, "name": "Maison", "sn": "X1"},
                                      {"gw": "VEL1", "sys": 4, "name": "Chauffe-eau"}])
        if path == f"remote/plants/{GW}/features":
            return web.json_response({"zones": [{"num": 1, "name": "Séjour", "roomSens": True},
                                                {"num": 2, "name": "Cachée", "isHidden": True}],
                                      "hpSys": True, "hpmpSys": False, "dhwProgSupported": True})
        if path.startswith(f"remote/dataItems/{GW}/get"):
            assert body["useCache"] is False
            return web.json_response({"items": [self._item(i["id"], i["zn"]) for i in body["items"]]})
        if path.startswith(f"remote/dataItems/{GW}/set"):
            for it in body["items"]:
                key = (it["id"], it["zone"])
                if self.apply_writes:
                    self.values[key] = it["value"]
                    if it["id"] == "ZoneComfortTemp" and self.values[("ZoneMode", 1)] == 2:
                        self.values[("ZoneDesiredTemp", 1)] = it["value"]
                    if it["id"] == "ZoneMode" and it["value"] == 2:
                        self.values[("ZoneDesiredTemp", 1)] = self.values[("ZoneComfortTemp", 1)]
            return web.json_response({"success": True})
        if path.startswith(f"remote/reports/{GW}/consSequencesApi8"):
            return web.json_response(self.consumption)
        return web.Response(status=404)

    def force(self, status: int, text: str = "", headers: dict | None = None, times: int = 1):
        for _ in range(times):
            self.forced.append((status, text, headers or {}))

    def expire_tokens(self):
        self.tokens.clear()
