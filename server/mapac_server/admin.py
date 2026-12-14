"""mapac-admin : initialisation (jeton d'appairage + super admin), rotation du jeton, réinitialisation."""
from __future__ import annotations

import argparse
import datetime as dt
import os
import pwd
import sys

from .accounts import AccessError, Accounts
from .config import DEFAULT_CONF
from .server import open_all

CRED_FILE = "/etc/mapac/premiers-identifiants.txt"


def _fix_owner(cfg) -> None:
    """Exécuté en root : rend les données au compte système « mapac »."""
    if os.geteuid() != 0:
        return
    try:
        pw = pwd.getpwnam("mapac")
    except KeyError:
        return
    for root, dirs, files in os.walk(cfg.data_dir):
        os.chown(root, pw.pw_uid, pw.pw_gid)
        for f in files:
            path = os.path.join(root, f)
            os.chown(path, pw.pw_uid, pw.pw_gid)
            os.chmod(path, 0o600)


def _reveal(lines: list[str], file_path: str) -> None:
    text = "\n".join(lines) + "\n"
    print("=" * 66)
    print(text, end="")
    print("=" * 66)
    if file_path:
        try:
            os.makedirs(os.path.dirname(file_path), exist_ok=True)
            fd = os.open(file_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(text)
            os.chmod(file_path, 0o600)
            print(f"Copie dans {file_path} (lisible par root seulement) : note ces informations puis supprime "
                  f"le fichier : sudo rm {file_path}")
        except OSError as e:
            print(f"(Impossible d'écrire {file_path} : {e})")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mapac-admin", description="Administration du serveur Ma PAC")
    ap.add_argument("--config", default=os.environ.get("MAPAC_CONFIG", DEFAULT_CONF))
    ap.add_argument("--no-file", action="store_true", help="n'écrit pas le fichier root-only, affiche seulement")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="crée le jeton d'appairage et le super admin (une seule fois)")
    sub.add_parser("rotate-pairing-token", help="nouveau jeton d'appairage ; révoque tous les appareils")
    sub.add_parser("reset-superadmin", help="nouveau mot de passe super admin (à changer à la connexion)")
    sub.add_parser("devices", help="liste les appareils appairés")
    rv = sub.add_parser("revoke-device", help="révoque un appareil")
    rv.add_argument("device_id")
    sub.add_parser("status", help="état de l'initialisation")
    ex = sub.add_parser("export-temperatures", help="export CSV (;) des températures intérieure / extérieure")
    ex.add_argument("--since", help="AAAA-MM-JJ (inclus)")
    ex.add_argument("--until", help="AAAA-MM-JJ (inclus)")
    args = ap.parse_args(argv)

    me = pwd.getpwuid(os.geteuid()).pw_name
    if me not in ("root", "mapac") and not os.environ.get("MAPAC_DATA_DIR") and args.config == DEFAULT_CONF:
        print("mapac-admin doit être lancé en root : sudo mapac-admin " + args.cmd, file=sys.stderr)
        return 2
    cfg, store, _box = open_all(args.config)
    acc = Accounts(store, cfg.session_days)
    out_file = "" if args.no_file else CRED_FILE
    stamp = dt.datetime.now().strftime("%d/%m/%Y %H:%M")
    try:
        if args.cmd == "init":
            if acc.initialized():
                print("Déjà initialisé. Utilise « mapac-admin rotate-pairing-token » ou « mapac-admin reset-superadmin ».")
                return 0
            token, user, pw = acc.init()
            _reveal([f"Ma PAC – premiers identifiants ({stamp})",
                     "",
                     f"Jeton d'appairage : {token}",
                     f"Super admin       : {user}",
                     f"Mot de passe      : {pw}",
                     "",
                     "1) Dans l'appli : saisis l'adresse HTTPS du serveur et ce jeton.",
                     "2) Connecte-toi avec le super admin ; l'appli te demandera un nouveau mot de passe."],
                    out_file)
        elif args.cmd == "rotate-pairing-token":
            token = acc.rotate_pairing_token()
            _reveal([f"Ma PAC – nouveau jeton d'appairage ({stamp})", "", f"Jeton d'appairage : {token}", "",
                     "Tous les appareils appairés ont été révoqués : réappaire-les avec ce jeton."], out_file)
        elif args.cmd == "reset-superadmin":
            user, pw = acc.reset_superadmin()
            _reveal([f"Ma PAC – super admin réinitialisé ({stamp})", "", f"Super admin  : {user}",
                     f"Mot de passe : {pw}", "", "À changer à la prochaine connexion."], out_file)
        elif args.cmd == "devices":
            for d in acc.devices():
                seen = dt.datetime.fromtimestamp(d["last_seen"]).strftime("%d/%m/%Y %H:%M") if d["last_seen"] else "-"
                print(f"{d['id']}  {d['name']:<30} vu {seen}  {'RÉVOQUÉ' if d['revoked'] else 'actif'}")
        elif args.cmd == "revoke-device":
            acc.revoke_device(args.device_id)
            print("Appareil révoqué.")
        elif args.cmd == "export-temperatures":
            import csv
            from .controller import Controller, UserError
            try:
                data = Controller(cfg, store, _box).temperatures(args.since, args.until)
            except UserError as e:
                print(e.message, file=sys.stderr)
                return 2
            w = csv.writer(sys.stdout, delimiter=";", lineterminator="\n")
            w.writerow(["horodatage", "interieure_c", "exterieure_c", "consigne_c", "plant_mode"])
            for r in data["rows"]:
                w.writerow([r["time"]] + ["" if r[k] is None else r[k] for k in ("indoor", "outdoor", "setpoint", "plant_mode")])
            return 0
        elif args.cmd == "status":
            print("Initialisé :", "oui" if acc.initialized() else "non")
            print("Comptes :", len(acc.users()), "| Appareils actifs :", sum(not d["revoked"] for d in acc.devices()))
            print("Compte Ariston :", "configuré" if store.get("ariston_creds") else "non configuré")
    except AccessError as e:
        print("Erreur :", e.message, file=sys.stderr)
        return 1
    finally:
        store.close()
        _fix_owner(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
