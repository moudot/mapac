# Ma PAC – serveur : installation dans un conteneur LXC Debian

Paquet : `mapac-server_1.2.6_all.deb` (Debian 12 bookworm ou 13 trixie, sans Docker, dépendances
uniquement depuis les dépôts Debian). Vérifié sur bookworm (Python 3.11, aiohttp 3.8.4) et trixie (Python 3.13, aiohttp 3.11),
installation neuve et mises à jour 1.0.0 → 1.1.0 → 1.2.0 → 1.2.1 → 1.2.2.

## 1. Parcours de première mise en route (à lire en premier)

```bash
# dans le conteneur LXC, en root (ou sudo)
apt update
apt install ./mapac-server_1.2.6_all.deb     # crée l'utilisateur mapac, /etc/mapac, /var/lib/mapac, démarre mapac.service
mapac-admin init                              # UNE SEULE FOIS
```

`mapac-admin init` affiche **une seule fois** :
- le **jeton d'appairage** (256 bits aléatoires, stocké haché sur le serveur) ;
- le **super admin** `superadmin` et son **mot de passe initial** (aléatoire, haché argon2).

Une copie est écrite dans `/etc/mapac/premiers-identifiants.txt` (root seulement, 0600).
Note ces informations puis **supprime le fichier** : `rm /etc/mapac/premiers-identifiants.txt`.
Ces secrets ne passent jamais par journald. (Le paquet ne les génère pas pendant `apt install`,
car apt recopie sa sortie dans `/var/log/apt/term.log`.)

Ensuite (une fois le HTTPS en place, § 3) :
1. **Appairage** : dans l'appli, adresse `https://ton-domaine` + jeton d'appairage → `POST /api/v1/pair`.
   Le serveur remet à l'appareil un identifiant et un secret ; sans eux, aucune requête n'aboutit.
   Essais de jeton limités : 5 par IP et 20 au total par heure.
2. **Connexion** avec `superadmin` + mot de passe initial ; changement de mot de passe **obligatoire**
   (≥ 12 caractères, 3 types). Idem pour chaque compte créé par un admin.
3. **Administration > Compte Ariston** : saisir l'identifiant/mot de passe Ariston NET
   (`PUT /api/v1/admin/ariston`). Stockés chiffrés (AES‑256‑GCM, clé `/var/lib/mapac/secret.key`),
   jamais renvoyés, jamais journalisés. Tant que ce n'est pas fait, `status.ariston_configured = false`.
4. **Administration > Utilisateurs** / **Appareils** : créer des comptes, révoquer des appareils.

Commandes de secours :

| Commande | Effet |
|---|---|
| `mapac-admin rotate-pairing-token` | nouveau jeton ; **révoque tous les appareils** et sessions |
| `mapac-admin reset-superadmin` | nouveau mot de passe super admin (à changer à la connexion) |
| `mapac-admin devices` / `revoke-device ID` | lister / révoquer un appareil |
| `mapac-admin status` | état (initialisé, comptes, Ariston configuré) |

Rôles : **super admin** (unique : compte Ariston, admins, utilisateurs, appareils), **admin**
(gère les utilisateurs simples), **utilisateur** (scénarios, consigne, marche/arrêt, pression,
consommation ; ne gère ni comptes ni compte Ariston, ne change pas les seuils de pression).

## 2. Le service

- Unité `mapac.service`, utilisateur système `mapac`, écoute **127.0.0.1:8765 uniquement**.
- Config : `/etc/mapac/mapac.conf` (root:mapac 0640) – fuseau, port, ntfy… puis `systemctl restart mapac`.
- Données : `/var/lib/mapac` (SQLite `mapac.db`, clé `secret.key`, 0600). **Sauvegarder ce dossier**
  (base et clé ensemble, sinon le compte Ariston est à ressaisir).
- Journaux : `journalctl -u mapac -f` (aucun mot de passe ni jeton).
- Mise à jour (ex. 1.2.1 → 1.2.2), données conservées :
  ```bash
  systemctl stop mapac
  cp -a /var/lib/mapac /root/mapac-sauvegarde-$(date +%F)   # sauvegarde (base + clé)
  apt -o Dpkg::Options::=--force-confold install ./mapac-server_1.2.6_all.deb
  journalctl -u mapac -n 20                                 # vérifier « Ma PAC 1.2.6 »
  ```
  `--force-confold` garde ton `/etc/mapac/mapac.conf` modifié (ex. `listen = 0.0.0.0`) sans question ;
  la nouvelle option `trusted_proxies` est alors absente du fichier : ajoute-la à la main (§ 3 bis).
  La base est migrée automatiquement : anciens tarifs convertis en offres pleines/creuses/vertes
  (marquées « à vérifier » si la conversion est ambiguë), scénarios convertis en plages jour par jour.
  `mapac-admin init` n'est **pas** à relancer : jeton, comptes, appareils et compte Ariston sont conservés.
- Historique : 10 ans maximum (purge automatique quotidienne de la consommation, de la pression,
  du journal et des alertes de plus de 10 ans).
- Désinstallation : `apt remove mapac-server` ; `apt purge mapac-server` efface aussi données et utilisateur.

### Durcissement (optionnel)
`/usr/share/doc/mapac-server/hardening.conf` (ProtectSystem=strict, PrivateTmp…) :
```bash
mkdir -p /etc/systemd/system/mapac.service.d
cp /usr/share/doc/mapac-server/hardening.conf /etc/systemd/system/mapac.service.d/
systemctl daemon-reload && systemctl restart mapac
```
Testé OK sous systemd-nspawn. Dans un LXC **non privilégié sans `nesting`**, le service peut échouer
en `226/NAMESPACE` : supprimer alors le fichier (ou activer `nesting=1` dans Proxmox).

## 3. HTTPS par nom de domaine (jamais de HTTP en clair sur Internet)

Prérequis : un nom (ex. `pac.example.fr`) pointant vers ton IP, ports 80 et 443 redirigés vers le conteneur.

**Option A – Caddy (le plus simple, certificat automatique)**
```bash
apt install caddy
cp /usr/share/doc/mapac-server/examples/Caddyfile /etc/caddy/Caddyfile
sed -i 's/pac.example.fr/TON-DOMAINE/' /etc/caddy/Caddyfile
systemctl reload caddy
```

**Option B – nginx + certbot**
```bash
apt install nginx certbot python3-certbot-nginx
cp /usr/share/doc/mapac-server/examples/nginx-mapac.conf /etc/nginx/sites-available/mapac
sed -i 's/pac.example.fr/TON-DOMAINE/' /etc/nginx/sites-available/mapac
ln -s /etc/nginx/sites-available/mapac /etc/nginx/sites-enabled/
nginx -t && systemctl reload nginx
certbot --nginx -d TON-DOMAINE --redirect
```

Vérification : `curl https://TON-DOMAINE/api/v1/health` → `{"ok": true, ...}`.
Pare-feu : n'ouvrir que 80/443 ; le port 8765 ne doit jamais être exposé.

Alternative sans exposer de port : Tailscale (`tailscale serve`) – non packagé dans Debian, hors périmètre.

## 3 bis. Reverse proxy sur une autre machine

Exemple : proxy (Caddy ou nginx) sur `192.168.1.20`, conteneur Ma PAC sur `192.168.1.30`.

Dans `/etc/mapac/mapac.conf` du conteneur :
```ini
[server]
listen = 0.0.0.0
trusted_proxies = 192.168.1.20
```
`trusted_proxies` (défaut `127.0.0.1, ::1`) : seules ces IP (ou réseaux, ex. `192.168.1.0/24`) peuvent fournir
l'IP réelle du client via `X-Forwarded-For` ; sans cela, toutes les tentatives de connexion sembleraient venir
du proxy et la limite par IP bloquerait tout le monde (ou un client direct pourrait falsifier l'en-tête).

N'ouvre le port 8765 qu'au proxy, dans le conteneur (paquet Debian `nftables`) :
```bash
apt install nftables
cat > /etc/nftables.conf <<'NFT'
#!/usr/sbin/nft -f
flush ruleset
table inet filter {
  chain input {
    type filter hook input priority 0; policy accept;
    tcp dport 8765 ip saddr 192.168.1.20 accept
    tcp dport 8765 drop
  }
}
NFT
systemctl enable --now nftables
systemctl restart mapac
```
Sur la machine du proxy, remplace `127.0.0.1:8765` par `192.168.1.30:8765` dans le Caddyfile ou la conf nginx
(nginx envoie déjà `X-Forwarded-For`, Caddy aussi par défaut). Le trafic proxy → conteneur reste en HTTP sur le
réseau local : à réserver à un LAN de confiance.

## 4. Alertes ntfy (optionnel)
Dans `[ntfy]` de `/etc/mapac/mapac.conf` : `url`, `topic` (long et imprévisible), `token` éventuel.
Les alertes (pression hors seuils, palier non appliqué) sont aussi lisibles via `GET /api/v1/alerts`.

## 5. Offre d'électricité (coût en €)
Aucun prix n'est fourni : tant qu'un admin n'a pas saisi d'offre, les coûts répondent « tarif non configuré ».
Dans l'appli, **Administration > Tarifs** : nom de l'offre (libre), puis pour **Heures pleines**, **Heures
creuses** et **Heures vertes** : prix au kWh et une ou plusieurs plages (jours + début + fin). Les heures
pleines peuvent rester sans plage : elles couvrent alors tout le reste de la semaine. Abonnement mensuel
optionnel, **date d'effet** : lors d'un changement de prix, ajouter une nouvelle version, l'historique garde
les anciens prix. Coûts par heure, jour, mois et année, détaillés par catégorie (kWh et €).

## 6. Marche / arrêt chauffage et eau chaude
Indépendants dans l'appli ; côté Ariston, une seule valeur `PlantMode` (comme Home Assistant) :
chauffage + eau chaude = 1 (hiver), chauffage seul = 2, eau chaude seule = 0 (été), tout arrêté = 5.

Voir `README-technique.md` pour l'API et les limites.

## Températures intérieure / extérieure (1.2.5)
Le serveur enregistre, au plus une fois par `temperature_interval_min` (section `[tuning]` de `/etc/mapac/mapac.conf`, 15 par défaut, minimum 5),
la température ambiante de la zone (`ZoneMeasuredTemp`), la température extérieure (`OutsideTemp`, NULL si absente), la consigne effective et le `plant_mode`.
Il réutilise les lectures déjà faites (surveillance de pression et autres lectures d'état), sans appel Ariston supplémentaire. Conservation 10 ans.
Export CSV (séparateur `;`, heure de Paris) : `sudo mapac-admin export-temperatures --since 2026-12-01 --until 2026-12-31 > temperatures.csv`
Endpoint authentifié : `GET /api/v1/temperatures?since=AAAA-MM-JJ&until=AAAA-MM-JJ`.
