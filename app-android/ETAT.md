# Appli Android « Ma PAC » 1.2.1 (versionCode 4) – état au 11/12/2026

## Fait
- Kotlin + Compose + Material 3, identifiant `fr.mapac.app` (nouvel identifiant : désinstaller la 1.1 puis installer la 1.2 ;
  nouvelle clé de signature, voir ci-dessous). Français, charte violet/jaune claire et sombre (bandeau violet, cartes blanches arrondies,
  icônes au trait, barre de navigation basse, bouton rond « + », listes à chevrons, carrousel à bandeau jaune/vert).
- Logo : icône adaptative vectorielle (fond, premier plan maison + flamme + goutte, monochrome Android 13+).
- Accueil : « Bonjour <compte connecté> ! », carrousel (intérieur, eau chaude, extérieur, pression), consigne manuelle,
  cartes indépendantes Chauffage et Eau chaude (`POST /power {heating}` / `{dhw}`), températures du ballon et de consigne ECS.
- Scénarios : plages propres à chaque jour (7 jours visibles, retour à la ligne), « Copier ce jour vers… », vue semaine
  colorée par température, modifier / dupliquer / activer / supprimer.
- Conso : kWh par heure colorés par catégorie, coût jour/mois/année avec détail heures pleines/creuses/vertes.
- Réglages : Compte Ariston, Utilisateurs, Appareils, Offre d'électricité (nom libre, 3 catégories, prix + plages avec jours).
- WorkManager toutes les 15 min sur `/api/v1/alerts` -> notifications.
- Clé release `mapac-release.jks` + `keystore.properties` (0600, ignorés par .gitignore, mots de passe jamais affichés).
- Depuis le 11/12/2026 : nouvelle clé de signature au DN neutre (CN=Ma PAC, O=Ma PAC, C=FR), certificat SHA-256
  658a336e4b2239f1465a70f5cf05326cb93d9fe67a66d7dce1e9482d48cf8403. L'ancienne clé est conservée en `mapac-release-old.jks`
  (et ses propriétés en `keystore-old.properties`), 0600. Une appli signée avec l'ancienne clé ne peut pas être mise à jour
  par-dessus : désinstaller puis installer.
- 20 tests JVM (MockWebServer, formats, URL, 5 captures Roborazzi/Robolectric) ; lint release sans erreur ; R8 activé.
- Captures : `./gradlew testDebugUnitTest -Pscreens=true` -> `../captures/*.png`.

## Reste à faire
- Écran « Journal » des paliers (l'API `/api/v1/journal` existe).
- Essai réel sur téléphone avec le serveur derrière HTTPS.

## 1.2.3 (APK versionCode 6, serveur 1.2.3) – 11/12/2026
- Cause du bug Conso à 0 : sur la PAC réelle, les types 1 (chauffage) et 2 (eau chaude), recopiés par 24/25, sont de l'électricité en créneaux de 2 h (~12 valeurs) ; le serveur les rangeait en 1 h.
- Serveur : pas de chaque séquence détecté (champ de période s'il existe, sinon ~12 valeurs = 2 h, sinon liste historique pour 24 valeurs) ; créneaux de 2 h ancrés sur les heures paires locales, dernier créneau terminé.
- Sans types 20/21, les types 1/2 sont facturés comme électricité chauffage / eau chaude (24/25 jamais additionnés). Types inconnus libellés « Type N (inconnu) » (24/25 non définis dans python-ariston-api ni HA energy.py).
- Au démarrage, une fois : suppression des lignes énergie mal ancrées (relues au prochain relevé). Journal INFO « Consommation » : k, p, nombre de valeurs non nulles de chaque séquence.
- Appli : bouton « Relever maintenant » (1.2.2) ; l'affichage « chaleur produite » n'est plus déclenché car le serveur renvoie toujours source=electricity.
- Tests : 61 serveur, 23 appli (6 ignorés) ; mise à jour 1.2.2 → 1.2.3 vérifiée en chroot bookworm.

## 1.2.4 (APK versionCode 7, serveur 1.2.4) – 11/12/2026
- Accueil : bloc « Passage en manuel » (température + 3 choix) : « Jusqu'au prochain changement (HH h MM) » (masqué si aucun programme ; heure = next_change_at du serveur 1.2.4, sinon prochain changement de effective), « Jusqu'à… » (sélecteur d'heure, lendemain si l'heure est passée ; grisé « nécessite le serveur 1.2.4 » si le serveur est plus ancien), « Jusqu'à nouvel ordre » (le programme reste en pause).
- Manuel actif : « 21 °C jusqu'à 22 h 00 » ou « 21 °C · programme en pause », bouton « Reprendre le programme ». Libellés « prochain palier » / « reprise » supprimés.
- Serveur : POST /manual accepte « until » = horodatage (secondes epoch ou ISO 8601), futur et au plus 7 jours ; retour automatique au programme à cette heure, y compris après redémarrage (override persisté, vérifié à chaque tick). /status ajoute next_change_at. « next » et « resume » inchangés.
- Import historique : bloc shell autonome (import-histo/bloc.sh), pas de changement serveur.
- Tests : 62 serveur, 23 appli (6 ignorés).

## Serveur 1.2.5 – 11/12/2026 (APK inchangé)
- Table temperatures(at, indoor, outdoor, setpoint, plant_mode), schéma 3 ; relevé toutes les 15 min (temperature_interval_min), réutilise les lectures existantes ; purge 10 ans.
- Champs Ariston : ZoneMeasuredTemp (zone) et OutsideTemp (extérieur, seulement si l'installation a une sonde : fonction hasOutsideTemp côté HA) ; extérieur absent/null -> NULL.
- Export : sudo mapac-admin export-temperatures [--since AAAA-MM-JJ] [--until AAAA-MM-JJ] > temperatures.csv ; GET /api/v1/temperatures?since=&until= ; /status indique outdoor_available.
- Tests : 63 serveur ; mise à jour 1.2.4 → 1.2.5 vérifiée en chroot bookworm (schéma 3, données conservées).

## 1.2.6 (APK versionCode 8, serveur 1.2.6) – 11/12/2026
- Conso : chaque tranche de 2 h est répartie entre ses deux heures selon le fonctionnement de la PAC relevé toutes les 15 min (colonne temperatures.running : IsHeatingPumpOn, repli ZoneHeatRequest), au prorata du nombre d'échantillons « en marche » ; 50/50 si aucun échantillon ou tous à l'arrêt avec conso > 0. Même répartition pour le coût. Texte : « réparties selon le fonctionnement de la PAC relevé toutes les 15 min ».
- Scénarios : la légende des couleurs liste exactement les températures utilisées (semaine, cartes, éditeur) au lieu de 16/18/19,5/21/23 fixes.
- Heures creuses : classement serveur vérifié avec une offre réaliste (creuses 23:00–07:00, vertes) ; aucune anomalie reproduite côté serveur.
- Tests : 64 serveur, 23 appli (6 ignorés).

## 1.2.7 (APK versionCode 9) – 11/12/2026 (serveur inchangé, reste en 1.2.6)
- Bug « heures creuses » : cas réel du 11/12 rejoué (offre « Happy heure verte » : creuses 00:00–06:00, vertes 13:00–15:00, tous les jours ; données PAC réelles). Le serveur classe correctement en heure de Paris (0–5 h creuses, 6–12 h pleines, 13–14 h vertes, 15–23 h pleines), et l'appli colore chaque barre avec la catégorie de la bonne heure (13 h et 14 h vertes, 6 h pleines).
- Cause : l'axe du graphe « Électricité par heure » plaçait ses libellés en SpaceBetween : « 6 h », « 12 h » et « 18 h » étaient décalés vers la gauche, jusqu'à environ 1 h (« 12 h » sous la barre de 11 h). Les barres étaient donc lues une heure trop tard : 6 h lue bleue (barre de 5 h, creuses), 13 h lue violette (barre de 12 h, pleines), 14 h lue verte (barre de 13 h, vertes). Le vert signalé à 7 h n'est pas reproduit : 6 h et 7 h valent 0,001 kWh, trop petites pour être dessinées.
- Correctif appli : chaque libellé d'axe est centré sous sa barre (0, 6, 12, 18, 23 h).
- « Coût par catégorie » (jour, mois) vérifié : creuses 4,641 kWh / 0,89 €, vertes 2,096 kWh / 0,08 €, pleines 2,098 kWh / 0,51 € ; cohérent avec les catégories horaires.
- Tests : 65 serveur (nouveau test : catégorie de chaque heure 0–23 h pour cette offre + bloc coût), 24 appli (6 ignorés ; nouveau test de rejeu des réponses du cas réel, ressources test/resources/replay).

## Serveur 1.2.7 – 11/12/2026 (APK 1.2.7 inchangé)
- Cause : sur la PAC réelle, la séquence p=1 compte 24 valeurs par pas de 2 h (48 h) ; la règle « ~12 valeurs = 2 h, sinon 24 valeurs = 1 h sauf types 20/21 » la rangeait en 1 h, d'où 14,3 kWh affichés au lieu de 8,86.
- Correctif : sans types 20/21 (ni en base ni dans la réponse), les séquences p=1 des types 1, 2, 24 et 25 sont en pas de 2 h quel que soit le nombre de valeurs ; la dernière valeur est la tranche paire locale en cours (partielle, mise à jour au relevé suivant). Avec 20/21, comportement inchangé.
- Schéma 5 : au démarrage, une fois, suppression des lignes hours=1 des types 1, 2, 24 et 25, puis relevé au prochain passage du planificateur (limites anti-rafale inchangées). Les lignes hours=2 de l'import journalier restent ; un jour importé n'est remplacé que si la fenêtre relue le couvre en entier (le 09/12, couvert seulement à partir de ~22 h, est conservé) ; les jours rechargés par p=1 sont mémorisés (kv energy_p1_days).
- Tests : 66 serveur ; mise à jour 1.2.6 → 1.2.7 vérifiée en chroot bookworm (schéma 5, données conservées).

## APK 1.2.8 (versionCode 10) – 11/12/2026 (serveur inchangé)
- Conso : un appui sur le graphe « Électricité par heure » l'ouvre agrandi en plein écran ; un appui sur une barre affiche l'heure (ex. « 13 h – 14 h »), les kWh à 3 décimales avec « (estimé) » si la valeur vient d'une répartition, le prix en € et la catégorie tarifaire. Données déjà renvoyées (electricity/hourly et cost/day), aucun nouvel endpoint.
- Tests : 24 appli (6 ignorés).

## Serveur 1.2.8 – 11/12/2026 (APK inchangé)
- Cause : en 1.2.7, la dernière des 24 valeurs p=1 était ancrée sur la tranche paire locale en cours ; elle correspond en fait à la dernière tranche terminée, d'où toutes les tranches décalées de +2 h (volume juste). Le partage 50/50 observé vient de ce décalage : les échantillons running étaient lus sur la tranche décalée (souvent à l'arrêt, donc repli 50/50).
- Correctif : dernière valeur ancrée sur la dernière tranche paire locale terminée. Schéma 6 : au démarrage, une fois, suppression des lignes des types 1, 2, 24, 25 dans la fenêtre des 48 h relues, sauf les jours importés non couverts en entier (09/12) ; relecture au prochain passage du planificateur.
- Tests : 66 serveur, avec la séquence réelle du relevé de 21 h 51 (dump UTC) ; mise à jour 1.2.7 → 1.2.8 vérifiée en chroot bookworm (schéma 6).

## APK 1.2.9 (versionCode 11) – 12/12/2026 (serveur inchangé, reste en 1.2.8)
- Bug : à 13 h 39, Accueil affichait « consigne 18,0 °C » (Intérieur) et « Cible 18,0 °C · programme » (Passage en manuel), « prochain changement (13 h 00) » déjà passé, alors que l'appli Ariston montrait la zone en Manuel à 24,0 °C.
- Cause : l'appli ne relisait jamais la PAC en ouvrant l'accueil (GET /status seulement ; POST /refresh réservé au bouton Actualiser), donc `state.desired` (ZoneDesiredTemp) datait de la dernière lecture en arrière-plan (jusqu'à 15 min) ; « Passage en manuel » affichait la cible calculée du programme (`effective.temp`) et le libellé « programme », jamais la consigne réellement active ni un manuel réglé depuis l'appli Ariston. Le serveur ne réapplique pas le programme après un changement externe avant le palier suivant.
- Correctif (appli) : relecture de la PAC (POST /refresh, limité à 1/min côté serveur) à l'ouverture, à chaque retour au premier plan, chaque minute et 20 s après le prochain changement ; Intérieur garde `state.desired`, désormais à jour ; « Passage en manuel » affiche « Consigne <ZoneDesiredTemp> · <origine> » (manuelle, « manuelle (appli Ariston) » si la zone est en Manuel et diffère du programme, programme…), ajoute « programme X °C » en cas d'écart, et le sélecteur part de la consigne active ; un « prochain changement » déjà passé n'est plus proposé.
- Tests : 24 appli (6 ignorés), 0 échec. Signée avec la clé neutre (CN=Ma PAC).
