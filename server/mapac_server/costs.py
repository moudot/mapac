"""Électricité horaire estimée et calcul du coût selon des tarifs configurables (aucun tarif fourni par défaut)."""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

# type électricité (créneaux de 2 h sur GALEVO) -> type énergie thermique horaire servant à la répartition
ELEC_TO_THERMAL = {20: 1, 21: 2}   # chauffage élec <- chauffage énergie ; ECS élec <- ECS énergie
ELEC_LABEL = {20: "chauffage", 21: "ecs"}
NOT_CONFIGURED = "tarif non configuré"


def split_two_hour(value: float, t0: Optional[float], t1: Optional[float]) -> tuple[float, float, str]:
    """Répartit une valeur réelle de 2 h sur ses deux heures au prorata de l'énergie thermique.
    La somme des deux parts est exactement la valeur d'origine."""
    a, b = max(t0 or 0.0, 0.0), max(t1 or 0.0, 0.0)
    if a + b > 0:
        first = round(value * a / (a + b), 6)
        method = "prorata_thermique"
    else:
        first = round(value / 2, 6)
        method = "50_50"
    return first, value - first, method


def hourly_electricity(rows: list[dict], fallback_1_2: bool = False,
                       running: Optional[list] = None) -> dict[int, dict]:
    """rows : lignes de la table energy {type, start_utc, hours, value}.
    Renvoie {debut_heure_utc: {"chauffage": kWh, "ecs": kWh, "kwh": total, "estimated": bool, "methods": set}}."""
    thermal: dict[tuple[int, int], float] = {}
    for r in rows:
        if r["type"] in (1, 2) and r["hours"] == 1:
            thermal[(r["type"], r["start_utc"])] = r["value"]
    out: dict[int, dict] = {}

    def add(start: int, kind: str, kwh: float, estimated: bool, method: Optional[str]) -> None:
        h = out.setdefault(start, {"chauffage": 0.0, "ecs": 0.0, "kwh": 0.0, "estimated": False, "methods": set()})
        h[kind] += kwh
        h["kwh"] += kwh
        h["estimated"] = h["estimated"] or estimated
        if method:
            h["methods"].add(method)

    for r in rows:
        k = r["type"]
        if fallback_1_2:
            if k not in (1, 2):
                continue          # 24/25 recopient 1/2 : jamais additionnés
            kind = "chauffage" if k == 1 else "ecs"
            if r["hours"] == 1:
                add(r["start_utc"], kind, r["value"], False, None)
            else:
                p0, p1, method = split_by_running(r["value"], r["start_utc"], running)
                add(r["start_utc"], kind, p0, True, method)
                add(r["start_utc"] + 3600, kind, p1, True, method)
            continue
        if k not in ELEC_TO_THERMAL:
            continue
        kind = ELEC_LABEL[k]
        if r["hours"] == 1:
            add(r["start_utc"], kind, r["value"], False, None)
            continue
        # 1.2.6 : répartition selon le fonctionnement relevé, sinon 50/50
        p0, p1, method = split_by_running(r["value"], r["start_utc"], running)
        add(r["start_utc"], kind, p0, True, method)
        add(r["start_utc"] + 3600, kind, p1, True, method)
    return out


def split_by_running(value: float, start: int, running: Optional[list]) -> tuple[float, float, str]:
    """Répartit une tranche de 2 h selon le nombre d'échantillons « en marche » de chaque heure.
    Sans échantillon, ou tous à l'arrêt alors que la conso est > 0 : 50/50."""
    half = round(value / 2, 6)
    if running:
        n0 = sum(1 for at, r in running if r and start <= at < start + 3600)
        n1 = sum(1 for at, r in running if r and start + 3600 <= at < start + 7200)
        if n0 + n1 > 0:
            first = round(value * n0 / (n0 + n1), 6)
            return first, value - first, "fonctionnement"
    return half, value - half, "50_50"


# ================= offres : heures pleines / creuses / vertes =================
CATEGORIES = ("pleines", "creuses", "vertes")
CATEGORY_LABEL = {"pleines": "Heures pleines", "creuses": "Heures creuses", "vertes": "Heures vertes"}
DAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


def parse_hhmm(v) -> int:
    if isinstance(v, int):
        m = v
    else:
        try:
            h, mi = str(v).split(":")
            m = int(h) * 60 + int(mi)
        except ValueError:
            raise ValueError(f"Heure invalide : {v!r} (attendu HH:MM)") from None
    if not 0 <= m <= 1440:
        raise ValueError(f"Heure invalide : {v!r}")
    return 0 if m == 1440 else m


def fmt(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def _minutes(day: int, start: int, end: int) -> list[int]:
    """Minutes de la semaine couvertes ; fin <= début : passe minuit ; début = fin : 24 h."""
    s = (day - 1) * 1440 + start
    length = (end - start) if end > start else (1440 - start + end)
    return [(s + i) % 10080 for i in range(length)]


def _dayname(m: int) -> str:
    return f"{DAYS[m // 1440]} {fmt(m % 1440)}"


def _price(v, what: str) -> Optional[float]:
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{what} : nombre attendu.") from None
    if not 0 <= f <= 10:
        raise ValueError(f"{what} : valeur hors limites (0 à 10 €/kWh).")
    return f


def validate_offer(body: dict) -> dict:
    """Contrôle une version d'offre ; renvoie la forme normalisée stockée. Lève ValueError (message français).

    categories = {"pleines"|"creuses"|"vertes": {"price_eur_kwh": float, "plages": [{"days": [1..7], "start", "end"}]}}
    Une catégorie sans prix est ignorée. Les heures pleines sans plage couvrent « tout le reste » de la semaine.
    """
    name = str(body.get("name", "")).strip()[:60]
    if not name:
        raise ValueError("Nom de l'offre obligatoire.")
    try:
        eff = date.fromisoformat(str(body.get("effective_from", "")))
    except ValueError:
        raise ValueError("Date d'effet attendue : AAAA-MM-JJ.") from None
    sub = body.get("subscription_month_eur")
    if sub not in (None, ""):
        try:
            sub = float(sub)
        except (TypeError, ValueError):
            raise ValueError("Abonnement mensuel : nombre attendu.") from None
        if not 0 <= sub <= 1000:
            raise ValueError("Abonnement mensuel hors limites.")
    else:
        sub = None
    raw = body.get("categories")
    if not isinstance(raw, dict):
        raise ValueError("Catégories attendues : heures pleines, creuses, vertes.")
    unknown = set(raw) - set(CATEGORIES)
    if unknown:
        raise ValueError(f"Catégorie inconnue : {', '.join(sorted(unknown))}.")
    cats: dict = {}
    owner: dict[int, str] = {}
    for key in CATEGORIES:
        c = raw.get(key) or {}
        label = CATEGORY_LABEL[key]
        price = _price(c.get("price_eur_kwh"), label)
        plages_in = c.get("plages") or []
        if price is None:
            if plages_in:
                raise ValueError(f"{label} : indique le prix au kWh.")
            continue
        plages = []
        for i, p in enumerate(plages_in, 1):
            days = sorted({int(d) for d in (p.get("days") or [])})
            if not days or any(d < 1 or d > 7 for d in days):
                raise ValueError(f"{label}, plage {i} : choisis au moins un jour (lundi à dimanche).")
            st, en = parse_hhmm(p.get("start")), parse_hhmm(p.get("end"))
            for d in days:
                for m in _minutes(d, st, en):
                    if m in owner:
                        raise ValueError(f"{label}, plage {i} chevauche {owner[m]} ({_dayname(m)}).")
                    owner[m] = f"{label} plage {i}"
            plages.append({"days": days, "start": fmt(st), "end": fmt(en)})
        if not plages and key != "pleines":
            raise ValueError(f"{label} : ajoute au moins une plage horaire.")
        cats[key] = {"price_eur_kwh": price, "plages": plages}
    if not cats:
        raise ValueError("Indique au moins un prix (heures pleines, creuses ou vertes).")
    rest = "pleines" in cats and not cats["pleines"]["plages"]
    if not rest and len(owner) < 10080:
        missing = next(m for m in range(10080) if m not in owner)
        raise ValueError(f"Semaine non couverte (ex. {_dayname(missing)}) : ajoute une plage, "
                         "ou laisse les heures pleines sans plage pour couvrir le reste.")
    return {"name": name, "effective_from": eff.isoformat(), "subscription_month_eur": sub, "categories": cats}


def convert_legacy(name: str, periods: list[dict], default_price: Optional[float]) -> dict:
    """Ancien modèle 1.1.0 (plages libres avec prix) -> catégories. Libellé « creu/vert/plein » d'abord,
    sinon rang du prix (le plus cher = pleines, le moins cher = creuses, intermédiaire = vertes)."""
    review = False
    assign: dict[str, Optional[float]] = {}
    plages: dict[str, list] = {k: [] for k in CATEGORIES}

    def put(key, price, plage):
        nonlocal review
        if key in assign and assign[key] != price:
            review = True
        assign.setdefault(key, price)
        if plage:
            plages[key].append(plage)

    rest = []
    for p in periods:
        lab = str(p.get("label", "")).lower()
        key = "creuses" if "creu" in lab else "vertes" if "vert" in lab else "pleines" if "plein" in lab else None
        pl = {"days": p.get("days") or [1, 2, 3, 4, 5, 6, 7], "start": p["start"], "end": p["end"]}
        if key:
            put(key, p["price_eur_kwh"], pl)
        else:
            rest.append((p["price_eur_kwh"], pl))
    prices = sorted({pr for pr, _ in rest})
    for pr, pl in rest:
        if len(prices) == 1:
            key = "pleines" if "pleines" not in assign or assign["pleines"] == pr else "creuses" if "creuses" not in assign else "vertes"
        elif pr == prices[-1]:
            key = "pleines"
        elif pr == prices[0]:
            key = "creuses"
        else:
            key = "vertes"
        put(key, pr, pl)
    if len(prices) > 3:
        review = True
    cats = {k: {"price_eur_kwh": assign[k], "plages": plages[k]} for k in CATEGORIES if k in assign}
    if default_price is not None:
        if "pleines" in cats:
            review = True  # le prix hors plages ne peut plus être distinct des heures pleines
        else:
            cats["pleines"] = {"price_eur_kwh": default_price, "plages": []}
    if "pleines" in cats and cats["pleines"]["plages"] and default_price is not None:
        review = True
    return {"categories": cats, "needs_review": review}


@dataclass
class Offer:
    id: int
    name: str
    effective_from: date
    subscription_month: Optional[float]
    categories: dict
    needs_review: bool = False
    _week: Optional[list] = None

    def price(self, key: str) -> float:
        return self.categories[key]["price_eur_kwh"]

    def week(self) -> list[Optional[str]]:
        """Catégorie de chacune des 10 080 minutes de la semaine (lundi 00:00 = 0)."""
        if self._week is None:
            rest = "pleines" if ("pleines" in self.categories and not self.categories["pleines"]["plages"]) else None
            w: list[Optional[str]] = [rest] * 10080
            for key, c in self.categories.items():
                for p in c["plages"]:
                    for d in p["days"]:
                        for m in _minutes(d, parse_hhmm(p["start"]), parse_hhmm(p["end"])):
                            w[m] = key
            self._week = w
        return self._week

    def hour_minutes(self, local_start: datetime) -> Optional[dict[str, int]]:
        """Minutes de chaque catégorie dans l'heure ; None si une minute n'a pas de tarif."""
        base = (local_start.isoweekday() - 1) * 1440 + local_start.hour * 60 + local_start.minute
        w = self.week()
        out: dict[str, int] = {}
        for i in range(60):
            k = w[(base + i) % 10080]
            if k is None:
                return None
            out[k] = out.get(k, 0) + 1
        return out


def offer_from_row(r: dict) -> Offer:
    import json
    data = json.loads(r["categories"])
    return Offer(r["id"], r["name"], date.fromisoformat(r["effective_from"]), r["subscription"],
                 data["categories"], bool(data.get("needs_review")))


class Pricer:
    """Choisit la version d'offre en vigueur (date d'effet locale) et ventile chaque heure par catégorie."""

    def __init__(self, offers: list[Offer], tz: ZoneInfo):
        self.offers = sorted(offers, key=lambda t: t.effective_from)
        self.tz = tz

    @property
    def configured(self) -> bool:
        return bool(self.offers)

    def at(self, d: date) -> Optional[Offer]:
        cur = None
        for t in self.offers:
            if t.effective_from <= d:
                cur = t
        return cur

    def hour(self, start_utc: int, kwh: float) -> Optional[dict]:
        """{"eur", "categories": {clé: {"kwh", "eur", "price"}}} ou None si l'heure n'a pas de tarif."""
        local = datetime.fromtimestamp(start_utc, self.tz)
        t = self.at(local.date())
        mins = t.hour_minutes(local) if t else None
        if mins is None:
            return None
        cats, eur = {}, 0.0
        for k, n in mins.items():
            k_kwh = kwh * n / 60
            k_eur = k_kwh * t.price(k)
            eur += k_eur
            cats[k] = {"kwh": k_kwh, "eur": k_eur, "price": t.price(k)}
        return {"eur": eur, "categories": cats, "offer": t}

    def subscription(self, year: int, month: int) -> Optional[float]:
        """Abonnement du mois, au prorata des jours si la version change en cours de mois."""
        ndays = calendar.monthrange(year, month)[1]
        total, any_sub = 0.0, False
        for day in range(1, ndays + 1):
            t = self.at(date(year, month, day))
            if t and t.subscription_month is not None:
                total += t.subscription_month / ndays
                any_sub = True
        return round(total, 2) if any_sub else None


def local_range(tz: ZoneInfo, start: date, end: date) -> tuple[int, int]:
    """Bornes UTC [début, fin) des jours locaux start inclus à end exclu."""
    a = datetime.combine(start, datetime.min.time(), tz)
    b = datetime.combine(end, datetime.min.time(), tz)
    return int(a.astimezone(timezone.utc).timestamp()), int(b.astimezone(timezone.utc).timestamp())


def add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 février
        return d.replace(year=d.year + years, day=28)
