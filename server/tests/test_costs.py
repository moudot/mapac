import sqlite3
from datetime import date, datetime, timezone

import pytest

from fake_ariston import FakeAriston
from helpers import TZ, make, ts
from mapac_server import costs
from mapac_server.controller import UserError
from mapac_server.store import SCHEMA_VERSION, Store

# Tarifs FICTIFS, uniquement pour les tests (aucun tarif réel n'est fourni par le logiciel).
ALL = [1, 2, 3, 4, 5, 6, 7]
T_A = {"name": "Offre test A", "effective_from": "2026-01-01", "subscription_month_eur": 31.0,
       "categories": {"creuses": {"price_eur_kwh": 0.10, "plages": [{"days": ALL, "start": "22:00", "end": "06:00"}]},
                      "pleines": {"price_eur_kwh": 0.20, "plages": [{"days": ALL, "start": "06:00", "end": "22:00"}]}}}


def U(h, mi=0, d=7, mo=12, y=2026):
    """Début d'heure en UTC (secondes)."""
    return int(datetime(y, mo, d, h, mi, tzinfo=timezone.utc).timestamp())


def row(t, start, hours, v):
    return {"type": t, "start_utc": start, "hours": hours, "value": v}


# ---------- répartition 2 h -> 1 h ----------
def test_split_is_exact_and_prorata():
    a, b, m = costs.split_two_hour(1.3, 3.0, 1.0)
    assert m == "prorata_thermique" and a == pytest.approx(0.975) and a + b == 1.3
    a, b, m = costs.split_two_hour(0.7, 0.0, 0.0)
    assert m == "50_50" and a == 0.35 and a + b == 0.7
    a, b, m = costs.split_two_hour(0.9, None, 2.0)
    assert (a, b) == (0.0, 0.9)
    for v, t0, t1 in [(0.333333, 1.1, 2.2), (1e-5, 3, 7), (12.345678, 0.1, 0.2)]:
        a, b, _ = costs.split_two_hour(v, t0, t1)
        assert a + b == v  # exactitude bit à bit de la somme


def test_hourly_electricity_marks_estimates_and_keeps_totals():
    rows = [row(1, U(4), 1, 3.0), row(1, U(5), 1, 1.0), row(2, U(4), 1, 0.0), row(2, U(5), 1, 0.0),
            row(20, U(4), 2, 1.2), row(21, U(4), 2, 0.4), row(20, U(6), 2, 0.5)]
    h = costs.hourly_electricity(rows)
    assert h[U(4)]["chauffage"] == pytest.approx(0.6) and h[U(5)]["chauffage"] == pytest.approx(0.6)  # 1.2.6 : 50/50
    assert h[U(4)]["ecs"] == pytest.approx(0.2) and h[U(5)]["ecs"] == pytest.approx(0.2)  # repli 50/50
    assert h[U(4)]["methods"] == {"50_50"}
    assert h[U(6)]["chauffage"] == h[U(7)]["chauffage"] == 0.25  # pas de thermique -> 50/50
    assert all(v["estimated"] for v in h.values())
    assert sum(v["kwh"] for v in h.values()) == pytest.approx(1.2 + 0.4 + 0.5)


# ---------- offres pleines / creuses / vertes ----------
def test_validate_offer_rules():
    t = costs.validate_offer(T_A)
    assert set(t["categories"]) == {"pleines", "creuses"}
    with pytest.raises(ValueError, match="non couverte"):
        costs.validate_offer(dict(T_A, categories={"creuses": T_A["categories"]["creuses"]}))
    # heures pleines sans plage = tout le reste
    rest = costs.validate_offer(dict(T_A, categories={"creuses": T_A["categories"]["creuses"], "pleines": {"price_eur_kwh": 0.2}}))
    assert rest["categories"]["pleines"]["plages"] == []
    with pytest.raises(ValueError, match="chevauche"):
        costs.validate_offer(dict(T_A, categories=dict(T_A["categories"], vertes={"price_eur_kwh": 0.05,
                                  "plages": [{"days": [6], "start": "12:00", "end": "13:00"}]})))
    with pytest.raises(ValueError, match="prix"):
        costs.validate_offer(dict(T_A, categories={"vertes": {"plages": [{"days": [1], "start": "01:00", "end": "02:00"}]}}))
    with pytest.raises(ValueError, match="au moins une plage"):
        costs.validate_offer(dict(T_A, categories={"vertes": {"price_eur_kwh": 0.1}, "pleines": {"price_eur_kwh": 0.2}}))
    with pytest.raises(ValueError, match="jour"):
        costs.validate_offer(dict(T_A, categories={"pleines": {"price_eur_kwh": 0.2, "plages": [{"days": [], "start": "0:00", "end": "0:00"}]}}))
    with pytest.raises(ValueError, match="au moins un prix"):
        costs.validate_offer(dict(T_A, categories={}))
    with pytest.raises(ValueError, match="Catégorie inconnue"):
        costs.validate_offer(dict(T_A, categories={"bleues": {}}))
    with pytest.raises(ValueError, match="Date d'effet"):
        costs.validate_offer(dict(T_A, effective_from="01/01/2026"))


def _pricer(*bodies):
    import json
    offers = []
    for i, b in enumerate(bodies, 1):
        v = costs.validate_offer(b)
        offers.append(costs.offer_from_row({"id": i, "name": v["name"], "effective_from": v["effective_from"],
                                            "subscription": v["subscription_month_eur"],
                                            "categories": json.dumps({"categories": v["categories"]})}))
    return costs.Pricer(offers, TZ)


def test_pricer_categories_weekdays_and_half_hours():
    b = {"name": "Offre test B", "effective_from": "2026-12-01",
         "categories": {"pleines": {"price_eur_kwh": 0.30},
                        "vertes": {"price_eur_kwh": 0.05, "plages": [{"days": [6, 7], "start": "00:00", "end": "00:00"}]},
                        "creuses": {"price_eur_kwh": 0.10, "plages": [{"days": [1, 2, 3, 4, 5], "start": "12:30", "end": "14:00"}]}}}
    p = _pricer(T_A, b)
    h = p.hour(U(5, d=30, mo=11), 1.0)                       # 30/11 06:00 local : offre A, pleines
    assert h["eur"] == pytest.approx(0.20) and set(h["categories"]) == {"pleines"}
    assert p.hour(U(5), 1.0)["eur"] == pytest.approx(0.30)   # lundi 07/12 : offre B, reste = pleines
    h = p.hour(U(11), 2.0)                                   # 12:00–13:00 : 30 min pleines + 30 min creuses
    assert h["categories"]["pleines"]["kwh"] == pytest.approx(1.0) and h["categories"]["creuses"]["eur"] == pytest.approx(0.10)
    assert h["eur"] == pytest.approx(0.30 + 0.10)
    assert set(p.hour(U(12, d=12), 1.0)["categories"]) == {"vertes"}   # samedi
    assert p.hour(U(12, d=1, mo=1, y=2025), 1.0) is None              # avant toute version
    assert p.subscription(2026, 11) == 31.0 and p.subscription(2026, 12) is None
    q = _pricer(T_A, dict(T_A, name="Offre test C", effective_from="2026-12-17", subscription_month_eur=62.0))
    assert q.subscription(2026, 12) == pytest.approx(31 * 16 / 31 + 62 * 15 / 31, abs=0.01)


def test_convert_legacy_offers():
    old = [{"days": ALL, "start": "22:00", "end": "06:00", "price_eur_kwh": 0.1, "label": "HC"},
           {"days": ALL, "start": "06:00", "end": "22:00", "price_eur_kwh": 0.2, "label": ""}]
    c = costs.convert_legacy("x", old, None)
    assert c["categories"]["creuses"]["price_eur_kwh"] == 0.1 and c["categories"]["pleines"]["price_eur_kwh"] == 0.2
    assert not c["needs_review"]
    c = costs.convert_legacy("x", [{"days": [6], "start": "00:00", "end": "00:00", "price_eur_kwh": 0.05, "label": "Heures vertes"}], 0.3)
    assert c["categories"]["vertes"]["plages"][0]["days"] == [6] and c["categories"]["pleines"] == {"price_eur_kwh": 0.3, "plages": []}


# ---------- via le contrôleur ----------
def _seed(ctl):
    # lundi 07/12/2026 (UTC+1) : 2 h élec de 04:00 UTC (05:00–07:00 local) et 22:00 UTC (23:00–01:00 local)
    rows = [(1, U(4), 1, 3.0), (1, U(5), 1, 1.0), (20, U(4), 2, 1.2), (21, U(4), 2, 0.4),
            (1, U(22), 1, 0.0), (1, U(23), 1, 2.0), (20, U(22), 2, 0.8)]
    for t, s, h, v in rows:
        ctl.db.x("INSERT INTO energy(type,start_utc,hours,value) VALUES(?,?,?,?)", (t, s, h, v))


def test_electricity_and_costs_not_configured(tmp_path):
    ctl, _, _ = make(tmp_path, None)
    _seed(ctl)
    e = ctl.electricity_day("2026-12-07")
    assert [h["local"] for h in e["hours"]] == ["05:00", "06:00", "23:00"]  # 00:00 appartient au 08/12
    assert e["hours"][0]["kwh"] == pytest.approx(0.6 + 0.2) and e["hours"][0]["estimated"]
    assert e["hours"][2]["kwh"] == pytest.approx(0.4) and e["hours"][2]["method"] == "50_50"
    assert e["total_kwh"] == pytest.approx(2.0) and "estimée" in e["note"]
    assert ctl.electricity_day("2026-12-08")["hours"][0]["kwh"] == pytest.approx(0.4)
    for r in (ctl.cost_day("2026-12-07"), ctl.cost_month("2026-12"), ctl.cost_year("2026")):
        assert r == {"configured": False, "message": "tarif non configuré"}
    with pytest.raises(UserError):
        ctl.electricity_day("07/12/2026")


def test_costs_day_month_year(tmp_path):
    ctl, _, _ = make(tmp_path, None)
    _seed(ctl)
    ctl.save_tariff(T_A, "admin1")
    d = ctl.cost_day("2026-12-07")
    # 05:00 creuses 1.1 kWh x 0.10 ; 06:00 pleines 0.5 kWh x 0.20 ; 23:00 0 kWh
    assert d["energy_eur"] == pytest.approx(0.08 + 0.16 + 0.04, abs=0.005) and d["estimated"]  # 1.2.6 : 50/50
    assert [h["category"] for h in d["hours"]] == ["creuses", "pleines", "creuses"]
    assert d["by_category"]["creuses"]["kwh"] == pytest.approx(1.2) and d["by_category"]["pleines"]["eur"] == pytest.approx(0.16, abs=0.005)
    assert d["by_category"]["creuses"]["label"] == "Heures creuses" and d["by_category"]["creuses"]["price_eur_kwh"] == 0.1
    m = ctl.cost_month("2026-12")
    assert m["subscription_eur"] == 31.0 and m["energy_eur"] == pytest.approx(0.32, abs=0.01)
    assert m["total_eur"] == pytest.approx(31 + m["energy_eur"], abs=0.01) and len(m["days"]) == 2
    y = ctl.cost_year("2026")
    assert len(y["months"]) == 12 and y["subscription_eur"] == 31 * 12
    assert y["total_eur"] == pytest.approx(sum(x["total_eur"] for x in y["months"]), abs=0.01)
    assert y["months"][0]["kwh"] == 0
    assert y["by_category"]["pleines"]["eur"] + y["by_category"]["creuses"]["eur"] == pytest.approx(y["energy_eur"], abs=0.01)
    assert m["days"][0]["by_category"]["creuses"]["kwh"] == pytest.approx(1.2)
    with pytest.raises(UserError) as e:
        ctl.save_tariff(dict(T_A, name="Doublon"), "admin1")
    assert e.value.status == 409


def test_purge_keeps_exactly_ten_years(run, tmp_path):
    ctl, clock, _ = make(tmp_path, None)
    now = clock()
    old, recent = ts(2016, 12, 7, 4, 0), ts(2016, 12, 7, 6, 0)   # 10 ans + 1 h / 10 ans - 1 h
    for at in (old, recent):
        ctl.db.x("INSERT INTO energy(type,start_utc,hours,value) VALUES(1,?,1,1.0)", (int(at),))
        ctl.db.x("INSERT INTO pressure(at,bar) VALUES(?,1.5)", (at,))
        ctl.db.x("INSERT INTO alerts(at,kind,level,message) VALUES(?,'pression','info','x')", (at,))
        ctl.db.x("INSERT INTO journal(kind,executed_at,result,requests) VALUES('palier',?,'OK',0)", (at,))
    run(ctl.tick())  # non configuré : la purge quotidienne tourne quand même
    for table, col in (("energy", "start_utc"), ("pressure", "at"), ("alerts", "at"), ("journal", "executed_at")):
        assert [r[0] for r in ctl.db.q(f"SELECT {col} FROM {table}")] == [int(recent) if table == "energy" else recent]
    assert ctl.db.get("purged_at") == now
    ctl.db.x("INSERT INTO pressure(at,bar) VALUES(?,1.5)", (old,))
    run(ctl.tick())
    assert len(ctl.db.q("SELECT * FROM pressure")) == 2  # pas avant 24 h
    clock.t += 86400
    run(ctl.tick())
    assert len(ctl.db.q("SELECT * FROM pressure")) == 0  # 24 h plus tard, « recent » a lui aussi dépassé 10 ans


def test_pressure_history_no_longer_cut_at_30_days(run, tmp_path):
    async def go():
        fake = await FakeAriston().start()
        try:
            ctl, clock, _ = make(tmp_path, fake)
            await ctl.connect_ariston(fake.usr, fake.pwd)
            ctl.db.x("INSERT INTO pressure(at,bar) VALUES(?,1.4)", (clock() - 400 * 86400,))
            await ctl.refresh(force=True)
            assert len(ctl.db.q("SELECT * FROM pressure")) == 2
        finally:
            await fake.close()
    run(go())


def test_migration_from_1_0_0_keeps_data(tmp_path):
    from mapac_server.store import SCHEMA
    path = str(tmp_path / "mapac.db")
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)  # schéma 1.0.0, user_version 0
    db.execute("INSERT INTO energy VALUES(20, 1765000800, 2, 1.5)")
    db.execute("INSERT INTO kv VALUES('settings', '{\"default_temp\": 18.0}')")
    db.commit()
    db.close()
    s = Store(path)
    assert s.schema_version() == SCHEMA_VERSION == 6
    assert s.one("SELECT value FROM energy")[0] == 1.5 and s.get("settings")["default_temp"] == 18.0
    assert s.q("SELECT * FROM tariffs") == []
    s.close()
    assert Store(path).schema_version() == 6  # idempotent


def test_migration_from_1_1_0_converts_offers_and_scenarios(tmp_path):
    from mapac_server.store import MIGRATIONS, SCHEMA
    path = str(tmp_path / "mapac.db")
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    db.executescript(MIGRATIONS[0])
    db.execute("PRAGMA user_version = 1")  # base 1.1.0
    db.execute("INSERT INTO tariffs(name,effective_from,subscription,default_price,periods,created_at) VALUES"
               "('Offre',  '2026-01-01', 12.5, 0.25, ?, 0)",
               ('[{"days":[1,2,3,4,5,6,7],"start":"23:00","end":"07:00","price_eur_kwh":0.15,"label":"creuses"}]',))
    db.execute("INSERT INTO scenarios(name,enabled,days,plages,position) VALUES('Semaine',1,'[1,2]',"
               "'[{\"start\":390,\"end\":480,\"temp\":20.0}]',1)")
    db.commit()
    db.close()
    ctl, _, _ = make(tmp_path, None)
    assert ctl.db.schema_version() == 6
    t = ctl.tariffs()["tariffs"][0]
    assert t["name"] == "Offre" and t["subscription_month_eur"] == 12.5
    assert t["categories"]["creuses"] == {"price_eur_kwh": 0.15, "plages": [{"days": [1, 2, 3, 4, 5, 6, 7], "start": "23:00", "end": "07:00"}]}
    assert t["categories"]["pleines"] == {"price_eur_kwh": 0.25, "plages": []}
    sc = ctl.scenario_public(ctl.scenarios()[0])
    assert sc["days"] == [1, 2] and sc["schedule"]["2"] == [{"start": 390, "end": 480, "temp": 20.0}] and sc["schedule"]["6"] == []
