# Ma PAC

Projet personnel de pilotage d'une pompe à chaleur Ariston (Ariston NET), non affilié à Ariston.

- **`server/`** : serveur `mapac-server` 1.2.8 (Python ≥ 3.11, service systemd, paquet Debian `.deb`).
  Il détient le compte Ariston NET (chiffré), applique les scénarios de température, surveille la pression
  et relève la consommation. Installation : voir [`server/README.md`](server/README.md) ;
  API et détails techniques : [`server/README-technique.md`](server/README-technique.md).
- **`app-android/`** : appli Android « Ma PAC » 1.2.9 (Kotlin, Jetpack Compose, `fr.mapac.app`, Android 8.0+).
  Elle ne parle qu'au serveur, en HTTPS via un nom de domaine, après appairage par jeton puis connexion.
  Historique des versions : [`app-android/ETAT.md`](app-android/ETAT.md).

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
