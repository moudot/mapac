from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from mapac_server import engine as e

TZ = ZoneInfo("Europe/Paris")
WEEKDAYS = [1, 2, 3, 4, 5]


def at(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=TZ)


def sc(name, days, plages, enabled=True, sid=1):
    return e.Scenario(sid, name, enabled, days, [e.Plage(*p) for p in plages])


SEMAINE = sc("Semaine", WEEKDAYS, [(6 * 60 + 30, 8 * 60, 20.5), (17 * 60, 22 * 60, 21.0), (22 * 60, 23 * 60, 19.0)])


def test_target_inside_and_outside_plages():
    # 07/12/2026 = lundi
    assert e.scenario_target([SEMAINE], 17.0, at(2026, 12, 7, 7, 0)) == 20.5
    assert e.scenario_target([SEMAINE], 17.0, at(2026, 12, 7, 12, 0)) == 17.0
    assert e.scenario_target([SEMAINE], 17.0, at(2026, 12, 7, 22, 30)) == 19.0
    assert e.scenario_target([SEMAINE], 17.0, at(2026, 12, 12, 7, 0)) == 17.0  # samedi


def test_no_enabled_scenario_means_no_target():
    assert e.scenario_target([sc("x", [1], [(0, 60, 20)], enabled=False)], 17, at(2026, 12, 7, 0, 30)) is None
    assert e.next_palier([], 17, at(2026, 12, 7, 0)) is None


def test_next_palier_same_day_and_multi_levels():
    p = e.next_palier([SEMAINE], 17.0, at(2026, 12, 7, 5, 0))
    assert p.at == at(2026, 12, 7, 6, 30) and p.temp == 20.5
    p = e.next_palier([SEMAINE], 17.0, at(2026, 12, 7, 21, 0))
    assert p.at == at(2026, 12, 7, 22, 0) and p.temp == 19.0  # 3e niveau
    p = e.next_palier([SEMAINE], 17.0, at(2026, 12, 7, 22, 30))
    assert p.at == at(2026, 12, 7, 23, 0) and p.temp == 17.0


def test_next_palier_skips_weekend():
    p = e.next_palier([SEMAINE], 17.0, at(2026, 12, 11, 23, 30))  # vendredi soir
    assert p.at == at(2026, 12, 14, 6, 30)  # lundi


def test_plage_crossing_midnight_and_week_wrap():
    nuit = sc("Nuit", [7], [(23 * 60, 6 * 60, 18.0)])  # dimanche 23:00 -> lundi 06:00
    assert e.scenario_target([nuit], 16, at(2026, 12, 14, 2, 0)) == 18.0  # lundi 02:00
    p = e.next_palier([nuit], 16, at(2026, 12, 14, 2, 0))
    assert p.at == at(2026, 12, 14, 6, 0) and p.temp == 16


def test_overlaps_detected_with_details():
    other = sc("Télétravail", [1], [(7 * 60 + 30, 9 * 60, 21.5)], sid=2)
    ov = e.find_overlaps([SEMAINE, other])
    assert len(ov) == 1
    o = ov[0]
    assert (o.day, o.start, o.end) == (1, 7 * 60 + 30, 8 * 60)
    assert "Semaine" in o.describe() and "Télétravail" in o.describe() and "lundi 07:30–08:00" in o.describe()
    # adjacent ≠ chevauchement ; scénario désactivé ignoré
    assert e.find_overlaps([SEMAINE]) == []
    assert e.find_overlaps([SEMAINE, sc("off", [1], [(7 * 60, 8 * 60, 18)], enabled=False, sid=3)]) == []


def test_overlap_across_week_boundary():
    a = sc("A", [7], [(23 * 60, 2 * 60, 18)], sid=1)
    b = sc("B", [1], [(60, 3 * 60, 19)], sid=2)
    ov = e.find_overlaps([a, b])
    assert len(ov) == 1 and ov[0].day == 1 and ov[0].start == 60 and ov[0].end == 120


def test_overlap_priority_most_recent_start_wins():
    other = sc("Télétravail", [1], [(7 * 60 + 30, 9 * 60, 21.5)], sid=2)
    assert e.scenario_target([SEMAINE, other], 17, at(2026, 12, 7, 7, 0)) == 20.5
    assert e.scenario_target([SEMAINE, other], 17, at(2026, 12, 7, 7, 45)) == 21.5
    assert e.scenario_target([SEMAINE, other], 17, at(2026, 12, 7, 8, 30)) == 21.5


def test_validation_errors():
    bad = sc("", [], [(60, 60, 50)])
    errs = e.validate_scenario(bad)
    assert len(errs) >= 3


def test_dst_spring_forward_palier_at_skipped_hour():
    s = sc("DST", [7], [(2 * 60 + 30, 5 * 60, 20.0)])  # 29/03/2026 : 02:00 -> 03:00
    p = e.next_palier([s], 17, at(2026, 3, 29, 0, 0))
    assert p is not None and p.temp == 20.0
    assert p.at.utcoffset() == timedelta(hours=2)


def test_manual_override_until_next_palier_and_resume():
    now = at(2026, 12, 7, 12, 0)
    nxt = e.next_palier([SEMAINE], 17, now)
    o = e.Override(22.0, nxt.at, now)
    eff = e.effective([SEMAINE], 17, now, o, False)
    assert eff.temp == 22.0 and eff.source == "manuel" and eff.next_at == at(2026, 12, 7, 17, 0) and eff.next_temp == 21.0
    eff = e.effective([SEMAINE], 17, at(2026, 12, 7, 17, 1), o, False)
    assert eff.source == "scenario" and eff.temp == 21.0
    eff = e.effective([SEMAINE], 17, now, e.Override(23.0, None, now), False)
    assert eff.temp == 23.0 and eff.next_at is None
    assert e.effective([SEMAINE], 17, now, None, True).temp is None


def test_decide_catch_up_after_restart():
    # le serveur attendait le palier de 06:30, il redémarre à 09:10 : on applique la consigne de maintenant
    now = at(2026, 12, 7, 9, 10)
    eff = e.effective([SEMAINE], 17, now, None, False)
    d = e.decide(eff, 17.0, at(2026, 12, 7, 6, 30), now)
    assert d.kind == "rattrapage" and d.apply_temp == 17.0
    # à l'heure : palier
    d = e.decide(e.effective([SEMAINE], 17, at(2026, 12, 7, 6, 30), None, False), 17.0, at(2026, 12, 7, 6, 30), at(2026, 12, 7, 6, 30))
    assert d.kind == "palier" and d.apply_temp == 20.5
    # rien d'attendu, consigne déjà appliquée : rien
    d = e.decide(eff, 17.0, at(2026, 12, 7, 17, 0), now)
    assert d.apply_temp is None
    # scénarios modifiés -> mise à jour
    d = e.decide(eff, 19.0, at(2026, 12, 7, 17, 0), now)
    assert d.kind == "mise_a_jour" and d.apply_temp == 17.0
