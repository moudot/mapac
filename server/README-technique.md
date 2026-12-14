# Ma PAC – serveur : notes techniques

## Architecture
Python ≥ 3.11, uniquement des paquets Debian : `python3-aiohttp` (serveur HTTP + client),
`python3-argon2`, `python3-cryptography`, `sqlite3` (stdlib), `zoneinfo` + `tzdata`.

| Module | Rôle |
|---|---|
| `ariston_client.py` | client Ariston NET minimal (repris de python-ariston-api, MIT) : sérialisation, 1 s mini entre requêtes, 405 → une seule reconnexion, disjoncteur 429 |
| `engine.py` | calcul pur des scénarios : plage active, prochain palier, chevauchements, rattrapage |
| `controller.py` | planificateur, application des consignes, relecture, pression, consommation, journal |
| `accounts.py`, `security.py` | appairage, comptes/rôles, sessions, argon2, chiffrement AES‑GCM |
| `costs.py` | électricité horaire estimée, tarifs versionnés, calcul des coûts |
| `web.py` | API REST `/api/v1` |
| `admin.py` | `mapac-admin` |

## Authentification
Chaque requête (hors `GET /health`, `POST /pair`) porte `X-Device-Id` + `X-Device-Secret`
(appareil appairé, non révoqué) ; toutes sauf `POST /auth/login` portent aussi
`Authorization: Bearer <session>`, session liée à l'appareil, 30 jours, révocable.
Tant que `must_change_password` : seuls `/auth/me`, `/auth/password`, `/auth/logout` répondent.
Connexion limitée : 5 échecs/compte et 20/IP par 15 min (429). IP réelle lue dans
`X-Forwarded-For` seulement si la connexion vient d'une IP de `trusted_proxies` (défaut 127.0.0.1, ::1),
en remontant la chaîne depuis la droite.

## Points d'accès (JSON, erreurs `{"error": "..."}`)
| Méthode | Chemin | Rôle |
|---|---|---|
| GET | `/health` | public |
| POST | `/pair` `{token, device_name}` → `{device_id, device_secret}` | public, limité |
| POST | `/auth/login` `{username,password}` → `{token, expires_at, user}` | appareil |
| GET/POST | `/auth/me`, `/auth/logout`, `/auth/password {old_password,new_password}` | tous |
| GET/POST/PATCH/DELETE | `/admin/users[/{id}]` (`role`, `disabled`, `password`) | admin+ |
| GET/PATCH/DELETE | `/admin/devices[/{id}]` (`name`, `revoked`) | super admin |
| GET/PUT/DELETE | `/admin/ariston` (`{username,password}` en PUT), POST `/admin/ariston/test` | super admin |
| PUT | `/admin/installation {gw}` | super admin |
| GET | `/status` (état, consigne effective, prochain palier, manuel, marche/arrêt, 429, chevauchements) | tous |
| POST | `/refresh` (≥ 60 s d'écart) | tous |
| POST | `/scenarios/{id}/duplicate` (copie désactivée) | tous |
| GET/POST/PUT/DELETE | `/scenarios[/{id}]` `{name, enabled, schedule:{"1".."7": [{start,end,temp}]}}` : plages propres à chaque jour (minutes depuis 00:00 ; fin ≤ début = passe minuit) ; ancien format `{days, plages}` accepté | tous |
| GET/PUT | `/settings` (`default_temp` pour tous ; seuils pression, intervalle ≥ 5 min, conso : admin+) | tous |
| POST | `/manual {temp, until:"next"\|"resume"}`, `/resume` | tous |
| POST | `/power {heating?: bool, dhw?: bool}` (ancien `{on, scope}` accepté) | tous |
| GET | `/journal`, `/alerts?after_id=`, `/pressure?hours=`, `/energy?date=AAAA-MM-JJ` | tous |
| GET | `/electricity/hourly?date=AAAA-MM-JJ` → kWh par heure (`estimated`, `method`), total du jour | tous |
| GET | `/cost/day?date=`, `/cost/month?month=AAAA-MM` (jours + abonnement + total), `/cost/year?year=AAAA` (12 mois + total) | tous |
| GET | `/tariffs` (versions, version en vigueur) | tous |
| POST/PUT/DELETE | `/admin/tariffs[/{id}]` | admin+ |

## dataItems Ariston utilisés (source : python-ariston-api `ariston/const.py`, intégration HA)
- Lecture groupée en **une** requête `POST remote/dataItems/{gw}/get` : `PlantMode`,
  `HeatingCircuitPressure` (pression, bar), `OutsideTemp`, `DhwTemp`, `DhwMode`, `Holiday`,
  `ZoneMeasuredTemp`, `ZoneDesiredTemp`, `ZoneComfortTemp`, `ZoneEconomyTemp`, `ZoneMode`, `ZoneHeatRequest`.
- Consigne : `ZoneMode = 2` (MANUAL) si besoin, puis `ZoneComfortTemp`, puis relecture de
  `ZoneDesiredTemp` après 5 s → journal `OK` / `ECART` / `BLOQUE_429` / `ECHEC`.
  (En mode programmé, écrire `ZoneComfortTemp` modifierait le confort du programme : issue #519.)
- Marche/arrêt (1.2.0) : uniquement `PlantMode` (ariston/const.py : SUMMER 0, WINTER 1, HEATING_ONLY 2,
  COOLING 3, COOLING_ONLY 4, OFF 5, HOLIDAY 6), comme `climate.async_set_hvac_mode` de HA (été = eau chaude
  seule, hiver = chauffage + eau chaude, chauffage seul s'il est dans les options) :
  (chauffage, eau chaude) = (oui, oui) → 1 ; (oui, non) → 2 ; (non, oui) → 0 ; (non, non) → 5.
  Combinaison refusée (422) si la valeur n'est pas dans `options` de `PlantMode`. Lecture → écriture → relecture
  (3 requêtes). `DhwMode` n'est **pas** utilisé : sur GALEVO c'est le mode de fonctionnement ECS (liste
  `optTexts` propre à l'appareil), pas un interrupteur ; l'interrupteur ECS de HA n'existe que pour VELIS.
  Rallumer le chauffage remet `ZoneMode = 2` si une 1.1.0 l'avait mis à 0. Un changement fait depuis l'appli
  Ariston est suivi à la lecture suivante.
- Eau chaude : `DhwTemp` (consigne) et `DhwStorageTemperature` (ballon mesuré, ignoré s'il vaut son max comme
  dans la lib).
- Consommation : `GET remote/reports/{gw}/consSequencesApi8?usages=Ch%2CDhw`, ~1 fois par heure.
  Énergie thermique (types 1, 2) : **créneaux de 1 h**. Électricité/gaz (types 7, 10, 20, 21) sur
  GALEVO : **créneaux de 2 h** (alignés sur les heures paires UTC, comme `energy.py` de HA) –
  la conso électrique horaire n'est donc pas disponible, la granularité la plus fine est 2 h.

## Électricité horaire (estimée) – 1.1.0
Ariston ne donne l'électricité (types 20 chauffage, 21 ECS) que par tranches de 2 h. Chaque valeur
réelle de 2 h est répartie sur ses deux heures **au prorata de l'énergie thermique** de chaque heure
(type 1 pour le chauffage, type 2 pour l'ECS ; créneaux horaires réels), avec **repli 50/50** si
l'énergie thermique vaut 0 ou manque. La seconde part est calculée par différence : la somme des deux
heures est exactement la valeur d'origine, donc les totaux 2 h / jour / mois sont exacts. Chaque heure
porte `estimated: true` et `method` (`prorata_thermique`, `50_50`, ou `mesure` si la donnée est déjà horaire).
Total électrique = chauffage (20) + ECS (21) ; les types 8/9 (détail ECS) ne sont pas ajoutés (double compte).

## Tarifs et coûts
Offre (1.2.0) = `{name, effective_from (AAAA-MM-JJ), subscription_month_eur?, categories: {pleines|creuses|vertes:
{price_eur_kwh, plages:[{days:[1..7], start:"HH:MM", end:"HH:MM"}]}}}` ; heures pleines sans plage = reste de la semaine ;
coûts ventilés par catégorie (`by_category`, et `categories` par heure) ; fin ≤ début = passe minuit
(jour = jour du début), début = fin = 24 h. Plages qui se chevauchent refusées ; sans prix hors plages, la
semaine doit être entièrement couverte. La version en vigueur est celle de date d'effet la plus récente ≤ jour
local. Prix d'une heure = moyenne minute par minute (plages à la demi-heure gérées, conso supposée uniforme
dans l'heure). Abonnement : par mois, au prorata des jours si la version change en cours de mois. Heures
antérieures à la première version : `kwh_without_tariff`. Aucun tarif → `{"configured": false, "message": "tarif non configuré"}`.

## Base de données et rétention
Migrations par `PRAGMA user_version` (1.0.0 = 0, 1.1.0 = 1, 1.2.0 = 2 : offres par catégorie et scénarios jour par jour), chacune dans une transaction, sans perte de
données. Purge quotidienne (au premier passage du planificateur puis toutes les 24 h) de tout ce qui a plus
de 10 ans : `energy`, `pressure`, `journal`, `alerts` (la pression n'est plus tronquée à 30 jours, le journal
n'est plus limité à 2000 lignes).

## Budget de requêtes
- Palier : 3 requêtes (lecture, écriture consigne, relecture), 4 au premier passage en manuel, + login si jeton expiré.
- Pression/état : 1 lecture toutes les 15 min par défaut (réglable, jamais < 5 min).
- Consommation : 1 requête/heure. L'appli ne sollicite jamais Ariston directement.
- 429 : attente du délai annoncé (`Requests are blocked for N seconds` ou `Retry-After`) + 1 s,
  sinon 60 s doublés jusqu'à 30 min ; aucune requête pendant le blocage (persisté en base).
  Palier non appliqué : nouveaux essais à 2, 10, 30 min puis alerte.
- Redémarrage : le palier en cours est rattrapé (`rattrapage` dans le journal).

## Limites
API non documentée, usage tiers non supporté par Ariston (CGU) ; blocages 429 possibles au niveau du
compte. Seules les installations GALEVO (sys 3) sont gérées. Une zone pilotée (la première visible
par défaut).

## Tests
```bash
cd server && python3 -m pytest -q tests      # 57 tests, API Ariston simulée (tests/fake_ariston.py)
packaging/build-deb.sh ..                     # construit mapac-server_<version>_all.deb
sudo ../debtest/chroot-test.sh <chroot> <deb>
sudo ../debtest/upgrade-test.sh <chroot> <deb-1.0.0> <deb-1.1.0> # installe dans un chroot Debian propre, tests + démarrage
```
Aucun test ne contacte l'API réelle.
