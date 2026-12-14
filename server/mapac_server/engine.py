"""Moteur de scénarios (pur, sans E/S) : consigne cible, chevauchements, prochain palier, rattrapage.

Conventions :
- jours 1 = lundi … 7 = dimanche (isoweekday) ;
- une plage va de ``start`` (inclus) à ``end`` (exclu), en minutes depuis minuit ;
  si ``end <= start`` elle passe minuit et se termine le lendemain ;
- hors de toute plage active, la consigne est ``default_temp`` ;
- en cas de chevauchement, la plage commencée le plus récemment l'emporte
  (à égalité : l'ordre des scénarios, puis des plages). Les chevauchements sont signalés.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, time as dtime
from typing import Iterable, Optional
from zoneinfo import ZoneInfo

WEEK = 7 * 1440
DAY_NAMES = ["", "lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


@dataclass(frozen=True)
class Plage:
    start: int
    end: int
    temp: float

    @property
    def length(self) -> int:
        return self.end - self.start if self.end > self.start else self.end + 1440 - self.start


@dataclass
class Scenario:
    id: int
    name: str
    enabled: bool
    days: list[int]
    plages: list[Plage]
    # 1.2.0 : plages propres à chaque jour (1 = lundi … 7 = dimanche) ; prioritaire sur days/plages
    schedule: dict = field(default_factory=dict)

    def day_plages(self) -> dict[int, list[Plage]]:
        if self.schedule:
            return {int(d): list(ps) for d, ps in sorted(self.schedule.items()) if ps}
        return {d: list(self.plages) for d in sorted(set(self.days))}


@dataclass(frozen=True)
class Interval:
    start: int  # minute de la semaine (0 = lundi 00:00)
    length: int
    temp: float
    scenario_index: int
    plage_index: int
    scenario_name: str
    day: int


@dataclass(frozen=True)
class Overlap:
    day: int
    start: int  # minute dans le jour
    end: int
    first: str
    second: str

    def describe(self) -> str:
        return (f"{DAY_NAMES[self.day]} {fmt_min(self.start)}–{fmt_min(self.end)} : "
                f"« {self.first} » chevauche « {self.second} »")


def fmt_min(m: int) -> str:
    m %= 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def validate_scenario(s: Scenario) -> list[str]:
    errors = []
    if not s.name.strip():
        errors.append("Le nom est obligatoire.")
    if s.schedule:
        if any(int(d) not in range(1, 8) for d in s.schedule):
            errors.append("Jour invalide (1 = lundi … 7 = dimanche).")
            return errors
    elif not s.days or any(d not in range(1, 8) for d in s.days):
        errors.append("Choisis au moins un jour (1 = lundi … 7 = dimanche).")
    dp = s.day_plages()
    if not any(dp.values()):
        errors.append("Ajoute au moins une plage horaire.")
    for d, plages in dp.items():
        where = f"{DAY_NAMES[d].capitalize()}, plage" if s.schedule else "Plage"
        for i, p in enumerate(plages, 1):
            if not (0 <= p.start < 1440 and 0 <= p.end < 1440):
                errors.append(f"{where} {i} : heure invalide.")
            if p.start == p.end:
                errors.append(f"{where} {i} : le début et la fin sont identiques.")
            if not (5.0 <= p.temp <= 35.0):
                errors.append(f"{where} {i} : température hors limites (5–35 °C).")
        # chevauchement à l'intérieur d'un même jour
        for i in range(len(plages)):
            for j in range(i + 1, len(plages)):
                a, b = plages[i], plages[j]
                for sh in (-1440, 0, 1440):
                    if max(a.start, b.start + sh) < min(a.start + a.length, b.start + sh + b.length):
                        errors.append(f"{where}s {i + 1} et {j + 1} se chevauchent.")
                        break
    return errors


def intervals(scenarios: Iterable[Scenario], only_enabled: bool = True) -> list[Interval]:
    out = []
    for si, s in enumerate(scenarios):
        if only_enabled and not s.enabled:
            continue
        for d, plages in s.day_plages().items():
            for pi, p in enumerate(plages):
                out.append(Interval((d - 1) * 1440 + p.start, p.length, p.temp, si, pi, s.name, d))
    return out


def find_overlaps(scenarios: list[Scenario], only_enabled: bool = True) -> list[Overlap]:
    ivs = intervals(scenarios, only_enabled)
    found: list[Overlap] = []
    for i in range(len(ivs)):
        for j in range(i + 1, len(ivs)):
            a, b = ivs[i], ivs[j]
            for shift in (-WEEK, 0, WEEK):
                s = max(a.start, b.start + shift)
                e = min(a.start + a.length, b.start + shift + b.length)
                if s < e:
                    day = (s % WEEK) // 1440 + 1
                    found.append(Overlap(day, s % 1440, e % 1440 if e % 1440 else 1440,
                                         _label(a), _label(b)))
    found.sort(key=lambda o: (o.day, o.start))
    return found


def _label(iv: Interval) -> str:
    return f"{iv.scenario_name} (plage {iv.plage_index + 1})"


def week_minute(dt: datetime) -> int:
    return (dt.isoweekday() - 1) * 1440 + dt.hour * 60 + dt.minute


def active_interval(ivs: list[Interval], wm: int) -> Optional[Interval]:
    best: Optional[Interval] = None
    best_key = None
    for iv in ivs:
        since = (wm - iv.start) % WEEK
        if since < iv.length:
            key = (since, iv.scenario_index, iv.plage_index)
            if best_key is None or key < best_key:
                best, best_key = iv, key
    return best


def scenario_target(scenarios: list[Scenario], default_temp: float, local: datetime) -> Optional[float]:
    """Consigne voulue par les scénarios à l'instant ``local`` (None si aucun scénario actif)."""
    ivs = intervals(scenarios)
    if not ivs:
        return None
    iv = active_interval(ivs, week_minute(local))
    return iv.temp if iv else default_temp


@dataclass(frozen=True)
class Palier:
    at: datetime  # heure locale (aware)
    temp: float


def next_palier(scenarios: list[Scenario], default_temp: float, now: datetime) -> Optional[Palier]:
    """Prochain changement de consigne strictement après ``now`` (aware), sur 8 jours."""
    ivs = intervals(scenarios)
    if not ivs:
        return None
    tz = now.tzinfo
    bounds = sorted({iv.start % 1440 for iv in ivs} | {(iv.start + iv.length) % 1440 for iv in ivs})
    today = now.date()
    for offset in range(0, 9):
        day = today + timedelta(days=offset)
        for m in bounds:
            naive = datetime.combine(day, dtime(m // 60, m % 60))
            at = _localize(naive, tz)
            if at <= now:
                continue
            # comparaison en heure murale (la plage est définie en heure locale, même un jour de changement d'heure)
            before = scenario_target(scenarios, default_temp, naive - timedelta(minutes=1))
            after = scenario_target(scenarios, default_temp, naive)
            if after is not None and after != before:
                return Palier(at, after)
    return None


def _localize(naive: datetime, tz) -> datetime:
    """Heure locale -> aware ; une heure inexistante (passage à l'heure d'été) est décalée en avant."""
    aware = naive.replace(tzinfo=tz, fold=0)
    roundtrip = aware.astimezone(ZoneInfo("UTC")).astimezone(tz)
    if roundtrip.replace(tzinfo=None) != naive:  # heure sautée
        return roundtrip
    return aware


@dataclass
class Override:
    temp: float
    until: Optional[datetime]  # None = jusqu'à reprise
    set_at: datetime


@dataclass
class Effective:
    temp: Optional[float]
    source: str  # "scenario" | "manuel" | "eteint" | "aucun"
    next_at: Optional[datetime]
    next_temp: Optional[float]


def effective(scenarios: list[Scenario], default_temp: float, now: datetime,
              override: Optional[Override], power_off: bool) -> Effective:
    if power_off:
        return Effective(None, "eteint", None, None)
    nxt = next_palier(scenarios, default_temp, now)
    if override is not None and (override.until is None or now < override.until):
        if override.until is None:
            return Effective(override.temp, "manuel", None, None)
        return Effective(override.temp, "manuel", override.until,
                         scenario_target(scenarios, default_temp, override.until))
    t = scenario_target(scenarios, default_temp, now)
    if t is None:
        return Effective(None, "aucun", None, None)
    return Effective(t, "scenario", nxt.at if nxt else None, nxt.temp if nxt else None)


@dataclass
class Decision:
    apply_temp: Optional[float]
    kind: str  # "palier" | "rattrapage" | "mise_a_jour" | "aucune"
    planned_at: Optional[datetime]


def decide(eff: Effective, last_applied_temp: Optional[float], pending_at: Optional[datetime],
           now: datetime) -> Decision:
    """Faut-il écrire une consigne maintenant ?

    ``pending_at`` est l'heure du palier que le serveur attendait. S'il est dépassé (serveur arrêté,
    redémarrage…) on applique la consigne valable *maintenant* : c'est le rattrapage.
    """
    if eff.temp is None:
        return Decision(None, "aucune", None)
    if pending_at is not None and pending_at <= now:
        late = (now - pending_at) > timedelta(minutes=2)
        return Decision(eff.temp, "rattrapage" if late else "palier", pending_at)
    if last_applied_temp is None or abs(last_applied_temp - eff.temp) > 1e-6:
        return Decision(eff.temp, "mise_a_jour", now)
    return Decision(None, "aucune", None)
