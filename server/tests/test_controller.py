import json
from datetime import datetime, timezone

import pytest

from fake_ariston import GW, FakeAriston
from helpers import SEMAINE, make, ts
from mapac_server.controller import UserError


async def connected(tmp_path, t=None):
    fake = await FakeAriston().start()
    ctl, clock, acc = make(tmp_path, fake, t)
    await ctl.connect_ariston(fake.usr, fake.pwd)
    return fake, ctl, clock


def test_connect_stores_encrypted_creds_and_detects_zones(run, tmp_path):
    async def go():
        fake, ctl, _ = await connected(tmp_path)
        try:
            st = ctl.ariston_status()
            assert st["configured"] and st["installation"]["gw"] == GW
            assert st["installation"]["zones"] == [{"num": 1, "name": "Séjour"}]  # zone cachée ignorée
            assert [p["gw"] for p in st["plants"]] == [GW]  # GALEVO seulement
            dump = json.dumps(st) + (tmp_path / "mapac.db").read_bytes().decode("latin-1")
            assert fake.pwd not in dump and fake.usr not in dump
        finally:
            await fake.close()
    run(go())


def test_connect_rejects_bad_credentials(run, tmp_path):
    async def go():
        fake = await FakeAriston().start()
        ctl, _, _ = make(tmp_path, fake)
        try:
            with pytest.raises(UserError) as e:
                await ctl.connect_ariston(fake.usr, "mauvais")
            assert e.value.status == 401 and not ctl.ariston_configured()
        finally:
            await fake.close()
    run(go())


def test_apply_uses_at_most_four_requests_and_reads_back(run, tmp_path):
    async def go():
        fake, ctl, _ = await connected(tmp_path)
        try:
            n0 = len(fake.calls)
            res = await ctl.apply(21.5, "palier", None, None)
            assert res["result"] == "OK" and res["requests"] == 4  # get, ZoneMode=2, ZoneComfortTemp, get
            assert len(fake.calls) - n0 == 4
            assert fake.values[("ZoneMode", 1)] == 2 and fake.values[("ZoneComfortTemp", 1)] == 21.5
            n1 = len(fake.calls)
            res = await ctl.apply(19.0, "palier", None, None)
            assert res["requests"] == 3 and len(fake.calls) - n1 == 3  # déjà en manuel
            j = ctl.journal_entries()[0]
            assert j["read_desired"] == 19.0 and j["zone_mode_before"] == 2 and j["result"] == "OK"
        finally:
            await fake.close()
    run(go())


def test_apply_logs_gap_when_device_ignores_setpoint(run, tmp_path):
    async def go():
        fake, ctl, _ = await connected(tmp_path)
        try:
            fake.apply_writes = False
            res = await ctl.apply(22.0, "palier", None, None)
            assert res["result"] == "ECART" and "ZoneDesiredTemp relu = 19.0" in res["message"]
        finally:
            await fake.close()
    run(go())


def test_scheduler_applies_paliers_and_catches_up_after_restart(run, tmp_path):
    async def go():
        fake, ctl, clock = await connected(tmp_path)
        try:
            ctl.save_scenario(SEMAINE)
            await ctl.tick()  # 05:00 : hors plage -> 17 (mise à jour)
            assert fake.values[("ZoneComfortTemp", 1)] == 17.0
            assert ctl.status()["effective"]["next_temp"] == 20.5
            clock.t = ts(2026, 12, 7, 6, 30)
            await ctl.tick()
            assert fake.values[("ZoneComfortTemp", 1)] == 20.5
            assert ctl.journal_entries()[0]["kind"] == "palier"
            # serveur arrêté de 07:00 à 09:10 : le palier de 08:00 (17 °C) est rattrapé au redémarrage
            clock.t = ts(2026, 12, 7, 9, 10)
            ctl2 = type(ctl)(ctl.cfg, ctl.db, ctl.box, clock=clock, sleep=clock.sleep)
            await ctl2.tick()
            e = ctl2.journal_entries()[0]
            assert e["kind"] == "rattrapage" and e["requested"] == 17.0
            assert e["planned_at"] == ts(2026, 12, 7, 8, 0)
            n = len(fake.calls)
            await ctl2.tick()  # rien à faire : aucune requête
            assert len(fake.calls) == n
        finally:
            await fake.close()
    run(go())


def test_429_during_palier_schedules_retry_after_block(run, tmp_path):
    async def go():
        fake, ctl, clock = await connected(tmp_path)
        try:
            ctl.save_scenario(SEMAINE)
            fake.force(429, "Requests are blocked for 600 seconds")
            wait = await ctl.tick()
            assert ctl.journal_entries()[0]["result"] == "BLOQUE_429"
            assert ctl.status()["rate_limit"]["blocked_until"]
            assert 600 <= ctl.status()["retry"]["at"] - clock.t <= 610
            assert fake.count("consSequencesApi8") == 0  # pas de lecture de fond pendant le blocage
            n = len(fake.calls)
            clock.t += 300
            await ctl.tick()
            assert len(fake.calls) == n  # on respecte le blocage
            clock.t += 320
            await ctl.tick()
            assert ctl.journal_entries()[0]["result"] == "OK" and ctl.journal_entries()[0]["kind"] == "nouvel_essai"
        finally:
            await fake.close()
    run(go())


def test_manual_until_next_palier_then_scenarios_resume(run, tmp_path):
    async def go():
        fake, ctl, clock = await connected(tmp_path, ts(2026, 12, 7, 12, 0))
        try:
            ctl.save_scenario(SEMAINE)
            await ctl.tick()
            await ctl.manual(23.0, "next", "admin1")
            assert fake.values[("ZoneComfortTemp", 1)] == 23.0
            st = ctl.status()
            assert st["effective"]["source"] == "manuel" and st["override"]["until"] == ts(2026, 12, 7, 17, 0)
            clock.t = ts(2026, 12, 7, 17, 0)
            await ctl.tick()
            assert fake.values[("ZoneComfortTemp", 1)] == 21.0 and ctl.status()["override"] is None
            await ctl.manual(22.0, "resume", "admin1")
            clock.t = ts(2026, 12, 7, 22, 0)
            await ctl.tick()
            assert fake.values[("ZoneComfortTemp", 1)] == 22.0  # suspendu jusqu'à reprise
            await ctl.resume("admin1")
            assert fake.values[("ZoneComfortTemp", 1)] == 19.0
        finally:
            await fake.close()
    run(go())


@pytest.mark.parametrize("heating,dhw,mode", [(True, True, 1), (True, False, 2), (False, True, 0), (False, False, 5)])
def test_power_combinations_use_plant_mode(run, tmp_path, heating, dhw, mode):
    async def go():
        fake, ctl, _ = await connected(tmp_path)
        try:
            fake.values[("PlantMode", 0)] = 1 if mode != 1 else 5
            n = len(fake.calls)
            st = await ctl.set_power(heating, dhw, "admin1")
            assert fake.values[("PlantMode", 0)] == mode
            assert st["power"]["heating"] is heating and st["power"]["dhw"] is dhw
            writes = [b for _, p, b in fake.calls[n:] if p.startswith(f"remote/dataItems/{GW}/set")]
            assert [w["items"][0]["id"] for w in writes] == ["PlantMode"]   # uniquement PlantMode
            assert len(fake.calls) - n <= 3 + (4 if heating else 0)            # + palier réappliqué si chauffage
            j = [e for e in ctl.journal_entries(20) if e["kind"] == "marche_arret"][0]
            assert j["result"] == "OK"
        finally:
            await fake.close()
    run(go())


def test_power_each_side_independent_and_scheduler_pauses(run, tmp_path):
    async def go():
        fake, ctl, clock = await connected(tmp_path)
        try:
            ctl.save_scenario(SEMAINE)
            await ctl.tick()
            await ctl.set_power(False, None, "admin1")          # chauffage seul arrêté -> été
            assert fake.values[("PlantMode", 0)] == 0
            n = len(fake.calls)
            clock.t = ts(2026, 12, 7, 6, 30)
            await ctl.tick()
            assert not any("/set" in p for _, p, _ in fake.calls[n:])  # aucun palier pendant l'arrêt
            await ctl.set_power(None, False, "admin1")          # puis eau chaude -> arrêt
            assert fake.values[("PlantMode", 0)] == 5
            await ctl.set_power(True, None, "admin1")           # chauffage seul -> chauffage seul
            assert fake.values[("PlantMode", 0)] == 2 and fake.values[("ZoneComfortTemp", 1)] == 20.5
            await ctl.set_power(None, True, "admin1")           # + eau chaude -> hiver
            assert fake.values[("PlantMode", 0)] == 1
            st = ctl.status()["power"]
            assert st["heating"] and st["dhw"] and all(st["combinations"].values())
            assert ctl.status()["state"]["dhw_storage"] == 51.5
            # changement fait depuis l'appli Ariston : suivi à la lecture suivante
            fake.values[("PlantMode", 0)] = 0
            await ctl.refresh(force=True)
            assert ctl.status()["power"]["heating"] is False and ctl.status()["effective"]["source"] == "eteint"
        finally:
            await fake.close()
    run(go())


def test_power_unsupported_combination_is_refused(run, tmp_path):
    async def go():
        fake, ctl, _ = await connected(tmp_path)
        try:
            fake.plant_options = [0, 1, 5]   # pas de « chauffage seul »
            with pytest.raises(UserError) as e:
                await ctl.set_power(True, False, "admin1")
            assert e.value.status == 422 and "PlantMode 2" in e.value.message
            assert fake.values[("PlantMode", 0)] == 1
            assert ctl.status()["power"]["combinations"]["chauffage+sans_eau_chaude"] is False
        finally:
            await fake.close()
    run(go())


def test_legacy_zone_off_from_1_1_is_restored(run, tmp_path):
    async def go():
        fake, ctl, _ = await connected(tmp_path)
        try:
            fake.values[("ZoneMode", 1)] = 0
            ctl.db.put("power", {"off": True, "scope": "zone", "prev": 2})   # état laissé par la 1.1.0
            assert ctl.status()["power"]["heating"] is False
            await ctl.power(True, "zone", "admin1")                          # ancienne API conservée
            assert fake.values[("ZoneMode", 1)] == 2 and fake.values[("PlantMode", 0)] == 1
            assert ctl.status()["power"]["heating"] is True
        finally:
            await fake.close()
    run(go())


def test_pressure_alerts_and_periodic_read_interval(run, tmp_path):
    async def go():
        fake, ctl, clock = await connected(tmp_path)
        try:
            ctl.update_settings({"pressure_min": 1.2, "pressure_max": 2.5, "pressure_interval_min": 15}, admin=True)
            with pytest.raises(UserError):
                ctl.update_settings({"pressure_interval_min": 2}, admin=True)
            with pytest.raises(UserError):
                ctl.update_settings({"pressure_min": 0.8}, admin=False)
            await ctl.tick()
            assert ctl.status()["state"]["pressure"] == 1.6 and ctl.alerts() == []
            fake.values[("HeatingCircuitPressure", 0)] = 0.9
            n = len(fake.calls)
            clock.t += 60
            await ctl.tick()
            assert len(fake.calls) == n  # pas avant 15 min
            clock.t += 15 * 60
            await ctl.tick()
            a = ctl.alerts()
            assert len(a) == 1 and a[0]["level"] == "alerte" and "0.9 bar" in a[0]["message"]
            fake.values[("HeatingCircuitPressure", 0)] = 1.5
            clock.t += 15 * 60
            await ctl.tick()
            assert ctl.alerts()[0]["level"] == "info" and ctl.alerts(after_id=a[0]["id"])[0]["kind"] == "pression"
        finally:
            await fake.close()
    run(go())


def test_energy_buckets_hourly_and_two_hourly(run, tmp_path):
    async def go():
        fake, ctl, clock = await connected(tmp_path, ts(2026, 12, 7, 15, 20))
        try:
            fake.consumption = [
                {"k": 1, "p": 1, "v": [0.5] * 23 + [0.2]},
                {"k": 20, "p": 1, "v": [0.3] * 24},
                {"k": 20, "p": 2, "v": [5.0] * 7},
                {"k": 21, "p": 1, "v": [None] * 24},
            ]
            n = await ctl.fetch_energy()
            assert n == 48
            day = ctl.energy_day("2026-12-07")
            by = {s["type"]: s for s in day["series"]}
            assert by[1]["bucket_hours"] == 1 and by[20]["bucket_hours"] == 2
            # 1 h : dernier créneau = heure en cours (15:00 Paris = 14:00 UTC)
            assert by[1]["buckets"][-1]["local"] == "15:00" and by[1]["buckets"][-1]["kwh"] == 0.2
            # 2 h : dernier créneau de 2 h terminé sur la grille locale (15:20 Paris -> 12:00-14:00)
            assert by[20]["buckets"][-1]["local"] == "12:00"  # 1.2.3 : grille des heures paires locales
            assert 21 not in by
            assert by[1]["total_kwh"] == round(0.5 * 15 + 0.2, 3)
            # deux récupérations ne doublent pas les valeurs
            await ctl.fetch_energy()
            assert ctl.energy_day("2026-12-07")["series"][0]["total_kwh"] == by[1]["total_kwh"]
        finally:
            await fake.close()
    run(go())


def test_energy_fetched_at_most_hourly(run, tmp_path):
    async def go():
        fake, ctl, clock = await connected(tmp_path)
        try:
            await ctl.tick()
            await ctl.tick()
            clock.t += 1800
            await ctl.tick()
            assert fake.count("consSequencesApi8") == 1
            clock.t += 1900
            await ctl.tick()
            assert fake.count("consSequencesApi8") == 2
        finally:
            await fake.close()
    run(go())


def test_not_configured_does_nothing(tmp_path, run):
    ctl, _, _ = make(tmp_path, None)
    assert run(ctl.tick()) == 300.0
    st = ctl.status()
    assert st["ariston_configured"] is False and st["effective"] is None


def test_ariston_enums_come_as_floats_and_are_served_as_ints(run, tmp_path):
    """La vraie API Ariston renvoie PlantMode/ZoneMode en flottants (2.0) : le serveur sérialise des entiers."""
    import json as _json

    async def go():
        fake, ctl, _ = await connected(tmp_path)
        try:
            item = fake._item("PlantMode", 0)
            assert isinstance(item["value"], float) and all(isinstance(o, float) for o in item["options"])
            await ctl.set_power(True, False, "admin1")             # écriture + relecture : comparaisons en entiers
            st = ctl.status_payload() if hasattr(ctl, "status_payload") else ctl.status()
            txt = _json.dumps(st)
            s = _json.loads(txt)
            assert s["power"]["plant_mode"] == 2 and isinstance(s["power"]["plant_mode"], int)
            for k in ("plant_mode", "zone_mode"):
                assert isinstance(s["state"][k], int) and not isinstance(s["state"][k], bool)
            assert all(type(o) is int for o in s["state"]["plant_mode_options"] + s["state"]["zone_mode_options"])
            assert s["power"]["heating"] is True and s["power"]["dhw"] is False
            j = [e for e in ctl.journal_entries(20) if e["kind"] == "marche_arret"][0]
            assert j["result"] == "OK"
        finally:
            await fake.close()
    run(go())


def test_real_pac_types_1_2_24_25_two_hour_electricity_paris_grid(run, tmp_path, caplog):
    """PAC réelle : types 1/2 (et 24/25 qui les recopient) = électricité en créneaux de 2 h, ~12 valeurs.
    Graphe de l'appli Ariston le 11/12 (heure de Paris) : 04-06 ≈ 0,04 ; 12-14 = 2,8 ; 14-16 = 1,38."""
    import logging as _logging
    from datetime import datetime
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/Paris")

    async def go():
        fake, ctl, clock = await connected(tmp_path, ts(2026, 12, 11, 20, 27))
        try:
            # 12 valeurs ; la dernière (créneau en cours) est nulle ; avant : 18-20, 16-18, 14-16, 12-14, ...
            v1 = [0.0, 0.0, 2.4, 2.2, 0.041, 0.002, 0.0, 0.0, 2.808, 1.383, 0.0, None]
            # positions : [?, ?, 00-02, 02-04, 04-06, 06-08, 08-10, 10-12, 12-14, 14-16, 16-18, en cours]
            fake.consumption = [
                {"k": 1, "p": 1, "v": v1},
                {"k": 2, "p": 1, "v": [0.0] * 11 + [None]},
                {"k": 24, "p": 1, "v": v1},
                {"k": 25, "p": 1, "v": [0.0] * 11 + [None]},
                {"k": 20, "p": 2, "v": [1.0] * 7},
            ]
            with caplog.at_level(_logging.INFO, logger="mapac.controller"):
                await ctl.fetch_energy()
            logs = " ".join(r.getMessage() for r in caplog.records)
            assert "consommation" in logs.lower() and "k=20 p=2" in logs and "k=1 p=1 non_nulles=11" in logs
            rows = ctl.db.q("SELECT type, start_utc, hours, value FROM energy WHERE type=1 ORDER BY start_utc")
            assert rows and all(r["hours"] == 2 for r in rows)
            got = {datetime.fromtimestamp(r["start_utc"], tz).strftime("%H:%M"): r["value"] for r in rows
                   if datetime.fromtimestamp(r["start_utc"], tz).day == 11}
            assert got["04:00"] == 0.041 and got["12:00"] == 2.808 and got["14:00"] == 1.383
            assert got["00:00"] == 2.4 and got["02:00"] == 2.2 and got["16:00"] == 0.0
            e = ctl.electricity_day("2026-12-11")
            assert e["source"] == "electricity"
            by_hour = {h["local"]: h for h in e["hours"]}
            assert abs(by_hour["12:00"]["kwh"] + by_hour["13:00"]["kwh"] - 2.808) < 1e-6
            assert abs(by_hour["14:00"]["kwh"] + by_hour["15:00"]["kwh"] - 1.383) < 1e-6
            assert abs(by_hour["12:00"]["chauffage_kwh"] + by_hour["13:00"]["chauffage_kwh"] - 2.808) < 1e-6
            # 24/25 ne sont pas additionnés : total = somme des types 1 et 2 seulement
            assert abs(e["total_kwh"] - sum(v1[2:11])) < 1e-6
            ctl.save_tariff({"name": "Offre", "effective_from": "2026-01-01", "categories": {"pleines": {"price_eur_kwh": 0.2}}}, "admin1")
            c = ctl.cost_day("2026-12-11")
            assert c["configured"] and abs(c["kwh"] - sum(v1[2:11])) < 1e-3
            assert abs(c["energy_eur"] - round(sum(v1[2:11]) * 0.2, 2)) < 0.011
        finally:
            await fake.close()
    run(go())


def test_energy_grid_migration_drops_misaligned_rows_once(run, tmp_path):
    async def go():
        fake, ctl, clock = await connected(tmp_path, ts(2026, 12, 11, 20, 27))
        try:
            base = int(ts(2026, 12, 11, 16, 0))
            ctl.db.x("INSERT INTO energy VALUES(1, ?, 1, 2.808)", (base,))
            ctl.db.x("INSERT INTO energy VALUES(24, ?, 1, 2.808)", (base,))
            ctl.db.x("INSERT INTO energy VALUES(20, ?, 2, 1.0)", (int(ts(2026, 12, 11, 13, 0)),))   # heure impaire locale
            ctl.db.x("INSERT INTO energy VALUES(20, ?, 2, 1.0)", (int(ts(2026, 12, 11, 12, 0)),))   # correct
            ctl.db.delete("energy_grid_v123")
            ctl.db.put("energy_fetched_at", clock())
            assert ctl.fix_energy_grid() == 3
            left = [(r["type"], r["start_utc"]) for r in ctl.db.q("SELECT type, start_utc FROM energy")]
            assert left == [(20, int(ts(2026, 12, 11, 12, 0)))]
            assert ctl.db.get("energy_fetched_at") is None
            assert ctl.fix_energy_grid() == 0
        finally:
            await fake.close()
    run(go())


def test_manual_until_timestamp_returns_to_scenario_and_survives_restart(run, tmp_path):
    from zoneinfo import ZoneInfo
    from mapac_server.controller import UserError as _UE

    async def go():
        fake, ctl, clock = await connected(tmp_path, ts(2026, 12, 7, 10, 0))
        try:
            ctl.save_scenario(SEMAINE)
            now = clock()
            for bad in (now - 60, now + 8 * 86400, "pas une date", True):
                try:
                    await ctl.manual(21.0, bad, "admin1")
                    assert False, bad
                except _UE as e:
                    assert e.status == 400
            end = now + 3 * 3600
            await ctl.manual(21.5, end, "admin1")                      # secondes epoch
            assert ctl.status()["override"]["until"] == end
            assert ctl.effective().source == "manuel" and ctl.effective().temp == 21.5
            clock.t = end + 5                                          # rattrapage (comme après un redémarrage)
            await ctl.tick()
            assert ctl.status()["override"] is None and ctl.effective().source != "manuel"
            iso = datetime.fromtimestamp(clock() + 3600, ZoneInfo("Europe/Paris")).isoformat()
            await ctl.manual(20.0, iso, "admin1")                      # ISO 8601
            assert abs(ctl.status()["override"]["until"] - (clock() + 3600)) < 60
            await ctl.manual(20.0, "resume", "admin1")                 # compatibilité
            assert ctl.status()["override"]["until"] is None
        finally:
            await fake.close()
    run(go())


def test_temperatures_logged_from_periodic_read_exported_and_purged(run, tmp_path):
    async def go():
        fake, ctl, clock = await connected(tmp_path, ts(2026, 12, 7, 10, 0))
        try:
            n0 = len(fake.calls)
            await ctl.tick()
            assert ctl.db.q("SELECT COUNT(*) AS n FROM temperatures")[0]["n"] == 1
            r = ctl.db.q("SELECT * FROM temperatures")[0]
            assert r["indoor"] == 19.4 and r["outdoor"] == 6.5 and r["plant_mode"] == 1
            calls = len(fake.calls)
            clock.t += 5 * 60
            await ctl.tick()
            assert ctl.db.q("SELECT COUNT(*) AS n FROM temperatures")[0]["n"] == 1      # pas avant 15 min
            clock.t += 10 * 60
            await ctl.tick()
            assert ctl.db.q("SELECT COUNT(*) AS n FROM temperatures")[0]["n"] == 2
            fake.values[("OutsideTemp", 0)] = None
            clock.t += 15 * 60
            await ctl.tick()
            d = ctl.temperatures("2026-12-07", "2026-12-07")
            assert len(d["rows"]) == 3 and d["rows"][-1]["outdoor"] is None and d["outdoor_available"]
            assert d["rows"][0]["time"].endswith("+01:00")
            fake.values[("OutsideTemp", 0)] = None
            ctl.db.x("UPDATE temperatures SET outdoor=NULL")
            assert ctl.temperatures(None, None)["outdoor_available"] is False
            ctl.db.x("INSERT INTO temperatures(at,indoor,outdoor,setpoint,plant_mode) VALUES(1, 1, 1, 1, 1)")
            ctl.purge()
            assert ctl.db.q("SELECT COUNT(*) AS n FROM temperatures WHERE at=1")[0]["n"] == 0
        finally:
            await fake.close()
    run(go())


def test_two_hour_split_follows_running_samples(run, tmp_path):
    """1.2.6 : tranche de 2 h répartie selon les relevés « en marche » ; sinon 50/50. Cas type 1/2 = électricité."""
    from mapac_server import costs

    async def go():
        fake, ctl, clock = await connected(tmp_path, ts(2026, 12, 11, 20, 0))
        try:
            start = int(ts(2026, 12, 11, 12, 0))            # tranche 12:00–14:00 locale
            ctl.db.x("INSERT INTO energy(type,start_utc,hours,value) VALUES(1, ?, 2, 2.808)", (start,))
            # 1re heure : arrêt ; 2e heure : en marche -> tout sur la 2e heure
            for m, r in ((5, 0), (20, 0), (35, 0), (50, 0), (65, 1), (80, 1), (95, 1), (110, 0)):
                ctl.db.x("INSERT INTO temperatures(at,running) VALUES(?,?)", (start + m * 60, r))
            e = ctl.electricity_day("2026-12-11")
            by = {h["local"]: h["kwh"] for h in e["hours"]}
            assert by["12:00"] == 0 and abs(by["13:00"] - 2.808) < 1e-6
            # tous à l'arrêt alors que conso > 0 -> 50/50
            ctl.db.x("UPDATE temperatures SET running=0")
            by = {h["local"]: h["kwh"] for h in ctl.electricity_day("2026-12-11")["hours"]}
            assert abs(by["12:00"] - 1.404) < 1e-6 and abs(by["13:00"] - 1.404) < 1e-6
            # aucun échantillon -> 50/50
            ctl.db.x("DELETE FROM temperatures")
            by = {h["local"]: h["kwh"] for h in ctl.electricity_day("2026-12-11")["hours"]}
            assert abs(by["12:00"] - 1.404) < 1e-6
            # relevé de l'état de marche depuis la lecture existante
            await ctl.tick()
            row = ctl.db.q("SELECT running FROM temperatures ORDER BY at DESC LIMIT 1")[0]
            assert row["running"] in (0, 1, None)
        finally:
            await fake.close()
    run(go())


def test_real_offer_happy_heure_verte_category_each_hour_paris(run, tmp_path):
    """Cas réel du 11/12/2026, offre « Happy heure verte » (creuses 00:00–06:00, vertes 13:00–15:00, tous les jours).
    Heure de Paris : 0–5 h creuses, 13 h et 14 h vertes, le reste pleines. Bloc « Coût par catégorie » cohérent."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/Paris")
    expected = lambda h: "creuses" if h < 6 else ("vertes" if h in (13, 14) else "pleines")

    async def go():
        fake, ctl, clock = await connected(tmp_path, ts(2026, 12, 11, 20, 27))
        try:
            # 1.2.7 : séquence réelle de 24 valeurs par pas de 2 h, dernière = tranche en cours (20-22)
            v1 = [0.0, 0.0, 2.158, 1.933, 0.911, 0.005, 0.0, 0.0, 2.611, 0.025, 0.0, 0.0,
                  0.0, 0.0, 2.416, 2.213, 0.041, 0.002, 0.0, 0.0, 2.808, 1.383, 0.0, 0.0]
            fake.consumption = [{"k": 1, "p": 1, "v": v1}, {"k": 2, "p": 1, "v": [0.0] * 24},
                                {"k": 24, "p": 1, "v": v1}, {"k": 25, "p": 1, "v": [0.0] * 24}]
            await ctl.fetch_energy()
            ctl.save_tariff({"name": "Happy heure verte", "effective_from": "2026-12-01", "categories": {
                "pleines": {"price_eur_kwh": 0.2448, "plages": []},
                "creuses": {"price_eur_kwh": 0.1908, "plages": [{"days": [1, 2, 3, 4, 5, 6, 7], "start": "00:00", "end": "06:00"}]},
                "vertes": {"price_eur_kwh": 0.036, "plages": [{"days": [1, 2, 3, 4, 5, 6, 7], "start": "13:00", "end": "15:00"}]}}}, "a")
            c = ctl.cost_day("2026-12-11")
            got = {h["local"]: h for h in c["hours"]}
            assert {"%02d:00" % h for h in range(18)} <= set(got)
            for h in range(24):   # heures renvoyées (le créneau en cours, nul, n'est pas encore rangé)
                if "%02d:00" % h not in got:
                    continue
                hh = got["%02d:00" % h]
                assert hh["category"] == expected(h), (h, hh["category"])
                assert datetime.fromtimestamp(hh["start"], tz).hour == h
                assert list(hh["categories"]) == [expected(h)]
            # Les 24 heures, via le classement de l'offre en heure de Paris
            from mapac_server import costs
            offer = costs.offer_from_row(ctl.db.q("SELECT * FROM tariffs")[0])
            for h in range(24):
                start = datetime(2026, 12, 11, h, tzinfo=tz)
                mins = offer.hour_minutes(start)
                assert list(mins) == [expected(h)] and mins[expected(h)] == 60, (h, mins)
            # Coût par catégorie : somme des heures par catégorie, montants = kWh × prix
            agg = {}
            for hh in c["hours"]:
                for k, v in hh["categories"].items():
                    agg[k] = agg.get(k, 0.0) + v["kwh"]
            for k, price in (("pleines", 0.2448), ("creuses", 0.1908), ("vertes", 0.036)):
                assert abs(c["by_category"][k]["kwh"] - agg.get(k, 0.0)) < 1e-3, k
                assert abs(c["by_category"][k]["eur"] - round(agg.get(k, 0.0) * price, 2)) < 0.011, k
            assert abs(c["by_category"]["creuses"]["kwh"] - (2.416 + 2.213 + 0.041)) < 1e-3   # 00-06
            assert abs(c["by_category"]["vertes"]["kwh"] - (1.404 + 0.6915)) < 1e-3
            m = ctl.cost_month("2026-12")
            for k in ("pleines", "creuses", "vertes"):
                assert m["by_category"][k]["kwh"] >= c["by_category"][k]["kwh"] - 1e-3, k   # le mois inclut aussi le 10/12 (48 h)
        finally:
            await fake.close()
    run(go())


def test_real_24_values_two_hour_steps_v127(run, tmp_path):
    """PAC réelle (1.2.7) : séquence p=1 de 24 valeurs par pas de 2 h (48 h), dernière = tranche paire locale en cours.
    Lignes réelles hours=1 relevées vers 20 h 39 le 11/12 ; appli Ariston le 11/12 : 00-02 = 2,4 ; 02-04 = 2,2 ;
    04-06 = 0,04 ; 12-14 = 2,8 ; 14-16 = 1,38 ; total 8,86."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from mapac_server.store import Store
    tz = ZoneInfo("Europe/Paris")
    seq = [0.0, 0.0, 2.158, 1.933, 0.911, 0.005, 0.0, 0.0, 2.611, 0.025, 0.0, 0.0,
           0.0, 0.0, 2.416, 2.213, 0.041, 0.002, 0.0, 0.0, 2.808, 1.383, 0.0, 0.0]

    async def go():
        fake, ctl, clock = await connected(tmp_path, ts(2026, 12, 11, 21, 51))
        try:
            fake.consumption = [{"k": 1, "p": 1, "v": seq}, {"k": 2, "p": 1, "v": [0.0] * 24},
                                {"k": 24, "p": 1, "v": seq}, {"k": 25, "p": 1, "v": [0.0] * 24}]
            await ctl.fetch_energy()
            rows = ctl.db.q("SELECT type, start_utc, hours, value FROM energy WHERE type IN (1,24) AND value>0 ORDER BY start_utc")
            assert rows and all(r["hours"] == 2 for r in rows)
            got = {datetime.fromtimestamp(r["start_utc"], tz).strftime("%d %H:%M"): r["value"] for r in rows if r["type"] == 1}
            assert got == {"10 00:00": 2.158, "10 02:00": 1.933, "10 04:00": 0.911, "10 06:00": 0.005, "10 12:00": 2.611, "10 14:00": 0.025,
                           "11 00:00": 2.416, "11 02:00": 2.213, "11 04:00": 0.041, "11 06:00": 0.002,
                           "11 12:00": 2.808, "11 14:00": 1.383}
            e = ctl.electricity_day("2026-12-11")
            assert e["source"] == "electricity"
            assert abs(e["total_kwh"] - 8.863) < 0.005          # type 24 jamais compté
            by = {h["local"]: h["kwh"] for h in e["hours"]}
            assert abs(by["00:00"] + by["01:00"] - 2.416) < 1e-6 and abs(by["02:00"] + by["03:00"] - 2.213) < 1e-6
            assert abs(by["12:00"] + by["13:00"] - 2.808) < 1e-6 and abs(by["14:00"] + by["15:00"] - 1.383) < 1e-6
            # répartition 1.2.6 selon running : 12-14 tout sur 13 h
            st = int(ts(2026, 12, 11, 12, 0))
            for m, r in ((5, 0), (20, 0), (35, 0), (50, 0), (65, 1), (80, 1), (95, 1), (110, 1)):
                ctl.db.x("INSERT OR REPLACE INTO temperatures(at,running) VALUES(?,?)", (st + m * 60, r))
            by = {h["local"]: h["kwh"] for h in ctl.electricity_day("2026-12-11")["hours"]}
            assert by["12:00"] == 0 and abs(by["13:00"] - 2.808) < 1e-6
            # 1.2.8 : dernière valeur = dernière tranche terminée (18-20 à 21 h 51), pas la tranche en cours
            r = ctl.db.q("SELECT hours FROM energy WHERE type=1 AND start_utc=?", (int(ts(2026, 12, 11, 18, 0)),))
            assert r and r[0]["hours"] == 2
            assert not ctl.db.q("SELECT 1 FROM energy WHERE type=1 AND start_utc=?", (int(ts(2026, 12, 11, 20, 0)),))
            clock.t = ts(2026, 12, 11, 22, 5)
            fake.consumption[0]["v"] = seq[1:] + [0.7]
            await ctl.fetch_energy()
            r = ctl.db.q("SELECT hours, value FROM energy WHERE type=1 AND start_utc=?", (int(ts(2026, 12, 11, 20, 0)),))
            assert r and r[0]["hours"] == 2 and abs(r[0]["value"] - 0.7) < 1e-9
            g2 = {datetime.fromtimestamp(x["start_utc"], tz).strftime("%d %H:%M"): x["value"]
                  for x in ctl.db.q("SELECT start_utc, value FROM energy WHERE type=1 AND value>0")}
            assert g2["11 12:00"] == 2.808 and g2["11 00:00"] == 2.416
        finally:
            await fake.close()

        # migration 1.2.6 -> 1.2.7 : base en schéma 4 avec les lignes réelles de 1 h et le 09/12 importé (hours=2)
        path = tmp_path / "mig"
        path.mkdir()
        fake, ctl, clock = await connected(path, ts(2026, 12, 11, 20, 39))
        try:
            dbp = ctl.db
            real = [("10 23", 1.933), ("11 00", 0.911), ("11 01", 0.005), ("11 04", 2.611), ("11 05", 0.025),
                    ("11 10", 2.416), ("11 11", 2.213), ("11 12", 0.041), ("11 13", 0.002), ("11 16", 2.808), ("11 17", 1.383)]
            for k, v in real:
                d, h = k.split()
                for t in (1, 24):
                    dbp.x("INSERT INTO energy VALUES(?, ?, 1, ?)", (t, int(ts(2026, 12, int(d), int(h), 0)), v))
            imp = {}
            for h in range(0, 24, 2):
                for t in (1, 2):
                    s0 = int(ts(2026, 12, 9, h, 0))
                    dbp.x("INSERT INTO energy VALUES(?, ?, 2, ?)", (t, s0, 0.5))
                    imp[(t, s0)] = 0.5
            dbp.x("PRAGMA user_version = 4")
            dbp.put("energy_grid_v123", True)
            dbp.delete("energy_v127"); dbp.delete("energy_v128")   # base 1.2.6 : pas encore migrée
            dbp.put("energy_fetched_at", clock())
            # état après 1.2.7 (schéma 5) : lignes de 2 h décalées de +2 h
            for d, h, v in ((10, 2, 2.158), (10, 4, 1.933), (11, 2, 2.416), (11, 14, 2.808), (11, 20, 0.0)):
                for t in (1, 24):
                    dbp.x("INSERT OR REPLACE INTO energy VALUES(?, ?, 2, ?)", (t, int(ts(2026, 12, d, h, 0)), v))
            dbp.put("energy_p1_days", ["2026-12-10", "2026-12-11"])
            dbp.close()
            ctl2, _, _ = make(path, fake, ts(2026, 12, 11, 21, 51))
            assert ctl2.db.schema_version() == 6
            assert ctl2.db.q("SELECT COUNT(*) AS n FROM energy WHERE type IN (1,24) AND hours=2 AND start_utc>=? AND start_utc<?",
                             (int(ts(2026, 12, 10, 0, 0)), int(ts(2026, 12, 11, 21, 0))))[0]["n"] == 0   # 48 h à relire
            assert ctl2.migrate_energy_v128() == 0
            assert ctl2.db.q("SELECT COUNT(*) AS n FROM energy WHERE hours=1")[0]["n"] == 0
            assert ctl2.db.get("energy_fetched_at") is None           # relevé au démarrage
            for (t, s0), v in imp.items():
                assert ctl2.db.q("SELECT value FROM energy WHERE type=? AND start_utc=?", (t, s0))[0]["value"] == v
            # séquence : 09/12 22:00 relu avec une autre valeur -> ignoré (jour importé non couvert en entier)
            seq2 = list(seq)
            # index 0 = 18:00 - 23*2 h = 09/12 20:00
            assert datetime.fromtimestamp(ts(2026, 12, 11, 18, 0) - 46 * 3600, tz).strftime("%d %H") == "09 20"
            seq2[0] = 9.9
            fake.consumption = [{"k": 1, "p": 1, "v": seq2}, {"k": 2, "p": 1, "v": [0.0] * 24},
                                {"k": 24, "p": 1, "v": seq2}, {"k": 25, "p": 1, "v": [0.0] * 24}]
            await ctl2.fetch_energy()
            s22 = int(ts(2026, 12, 9, 20, 0))
            assert ctl2.db.q("SELECT value FROM energy WHERE type=1 AND start_utc=?", (s22,))[0]["value"] == 0.5
            e = ctl2.electricity_day("2026-12-11")
            assert abs(e["total_kwh"] - 8.863) < 0.005
            d10 = ctl2.electricity_day("2026-12-10")
            assert abs(d10["total_kwh"] - (2.158 + 1.933 + 0.911 + 0.005 + 2.611 + 0.025)) < 0.005
            assert ctl2.migrate_energy_v127() == 0
        finally:
            await fake.close()
    run(go())
