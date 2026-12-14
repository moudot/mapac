# Ma PAC

> **Projet « vibe codé »** : tout le code (serveur, appli Android, scripts, documentation) a été écrit avec l'aide
> d'une IA, puis testé (tests automatisés avec un faux serveur Ariston, essais sur émulateur). Projet personnel,
> fourni tel quel : relis le code avant de l'exposer sur Internet. Non affilié à Ariston.

Ma PAC sert à piloter et suivre une pompe à chaleur Ariston (Ariston NET) depuis son téléphone, via un petit serveur
que l'on héberge soi-même.

- **`server/`** : serveur `mapac-server` 1.2.8 (Python ≥ 3.11, service systemd, paquet Debian `.deb`).
  Il détient le compte Ariston NET (chiffré), applique les scénarios de température, surveille la pression
  et relève la consommation. Installation : voir [`server/README.md`](server/README.md) ;
  API et détails techniques : [`server/README-technique.md`](server/README-technique.md).
- **`app-android/`** : appli Android « Ma PAC » 1.2.9 (Kotlin, Jetpack Compose, `fr.mapac.app`, Android 8.0+).
  Elle ne parle qu'au serveur, en HTTPS via un nom de domaine, après appairage par jeton puis connexion.
  Historique des versions : [`app-android/ETAT.md`](app-android/ETAT.md).

## Utilité

**Objectif** : piloter et suivre sa PAC Ariston depuis une appli à soi, hébergée chez soi, sans passer par l'appli
officielle pour l'usage quotidien : consignes et programmes horaires, marche/arrêt, et suivi de la consommation
électrique avec son coût réel selon son contrat. Le serveur interroge le cloud Ariston NET (avec le compte du
propriétaire) ; l'appli, elle, ne parle jamais à Ariston, seulement à ton serveur, et plusieurs personnes du foyer
peuvent avoir chacune leur compte.

**Ce que l'on peut faire**

- **Accueil** : températures intérieure, eau chaude (ballon) et extérieure avec leurs consignes, pression du circuit,
  état du chauffage et de l'eau chaude ; actualisation à l'ouverture, au retour sur l'appli et chaque minute.
- **Passage en manuel** : fixer une consigne de chauffage, puis choisir sa durée : « Jusqu'au prochain changement »
  (retour au programme à la prochaine plage), « Jusqu'à… » (heure choisie, jusqu'à 7 jours) ou « Jusqu'à nouvel ordre » ;
  « Reprendre le programme » à tout moment.
- **Marche / arrêt** du chauffage et de l'eau chaude, indépendamment l'un de l'autre.
- **Scénarios** : programmes horaires de température plage par plage, propres à chaque jour de la semaine, avec vue
  « semaine » colorée par température ; créer, modifier, dupliquer, activer/désactiver, copier un jour vers d'autres.
- **Conso** : électricité par heure (chauffage et eau chaude), répartie en heures pleines / creuses / vertes, coût du
  jour, du mois et de l'année avec le détail par catégorie ; graphe agrandissable, détail d'une heure au toucher ;
  bouton « Relever maintenant » (au plus un relevé toutes les 5 min).
- **Offre d'électricité** : prix et plages horaires de son contrat (heures pleines, creuses, vertes), versionnés par
  date d'effet pour que l'historique garde les anciens prix.
- **Alertes** : notifications Android (pression du circuit basse ou haute puis revenue à la normale, consigne non appliquée
  après plusieurs essais), relevées toutes les 15 min.
- **Administration** : compte Ariston (stocké chiffré sur le serveur, jamais renvoyé), utilisateurs et rôles
  (super admin, admin, utilisateur), appareils appairés (révocation).
- **Sécurité** : HTTPS obligatoire, appairage de chaque téléphone par jeton puis connexion par compte, mots de passe
  hachés (argon2) ; l'appli ne contient aucun identifiant Ariston.

## Captures d'écran

Captures de l'appli 1.2.9 sur un émulateur Android, reliée à un serveur Ma PAC local et à un **simulateur** Ariston
(jamais la vraie API), avec des données fictives (compte « demo »).

| Accueil | Passage en manuel | Scénarios |
|:---:|:---:|:---:|
| <img src="docs/screenshots/01-accueil.png" width="240" alt="Accueil : températures et passage en manuel"> | <img src="docs/screenshots/02-passage-en-manuel.png" width="240" alt="Consigne manuelle active jusqu'au prochain changement"> | <img src="docs/screenshots/03-scenarios.png" width="240" alt="Programmes horaires de la semaine"> |

| Conso | Réglages | Offre d'électricité |
|:---:|:---:|:---:|
| <img src="docs/screenshots/04-conso.png" width="240" alt="Consommation, coût et électricité par heure"> | <img src="docs/screenshots/05-reglages.png" width="240" alt="Réglages d'administration"> | <img src="docs/screenshots/06-offre-electricite.png" width="240" alt="Offre heures pleines / creuses"> |

## Construire le .deb du serveur

Prérequis : Debian/Ubuntu avec `dpkg-deb`.

```bash
cd server
packaging/build-deb.sh            # produit ../mapac-server_1.2.8_all.deb
```

Tests (API Ariston simulée, aucun appel réel) :

```bash
cd server
python3 -m venv .venv && . .venv/bin/activate
pip install pytest aiohttp argon2-cffi cryptography
python3 -m pytest -q tests
```

Installation dans le conteneur (en root) : `apt install ./mapac-server_1.2.8_all.deb` puis `mapac-admin init`
(une seule fois : affiche le jeton d'appairage et le mot de passe initial du super admin).

## Construire l'APK Android

Prérequis : **JDK 17**, **SDK Android** avec la plateforme `android-36` et les build-tools `36.0.0`
(Gradle 8.14.3 est téléchargé par le wrapper).

1. Indiquer le SDK : copier `app-android/local.properties.example` en `app-android/local.properties`
   et renseigner `sdk.dir` (ou exporter `ANDROID_HOME`).
2. Configurer la signature (voir ci-dessous). Sans `keystore.properties`, l'APK release est produit **non signé**.
3. Construire :

```bash
cd app-android
./gradlew assembleRelease
# APK : app/build/outputs/apk/release/app-release.apk
./gradlew testDebugUnitTest lintRelease   # tests et lint (optionnel)
```

## Signer l'APK

Les **releases GitHub** sont signées avec une clé dédiée à ce dépôt (`CN=Ma PAC GitHub`, empreinte SHA-256 du
certificat : `f089f01f639a23b90f5a3a69048be386ed4bc61207f60b951bc183d746f28b99`). Cette clé privée n'est pas dans le
dépôt : **pour builder ta propre APK, il te faut ta propre clé** (une APK signée avec une autre clé ne s'installe pas
par-dessus celle d'une release : désinstalle d'abord l'ancienne).

1. Créer une clé de signature (une seule fois, à conserver précieusement : sans elle, impossible de mettre
   l'appli à jour par-dessus une version installée) :

```bash
cd app-android
keytool -genkeypair -v -keystore mapac-release.jks -alias mapac \
  -keyalg RSA -keysize 4096 -validity 10000 -dname "CN=Ma PAC, O=Ma PAC, C=FR"
```

2. Copier `app-android/keystore.properties.example` en `app-android/keystore.properties` et y mettre
   le nom du fichier, l'alias et les mots de passe choisis.
3. Relancer `./gradlew assembleRelease` : l'APK est signé avec cette clé.
   Vérification : `$ANDROID_HOME/build-tools/36.0.0/apksigner verify --print-certs app/build/outputs/apk/release/app-release.apk`.

## Secrets

Ne jamais committer : clés de signature (`*.jks`, `*.keystore`), `keystore.properties`, `local.properties`,
bases `*.db`, identifiants Ariston, jetons ou mots de passe. Ils sont couverts par [`.gitignore`](.gitignore).

Licence du serveur : MIT (voir `server/packaging/copyright` ; client Ariston inspiré de python-ariston-api, MIT).
