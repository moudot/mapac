"""Point d'entrée du service (mapac-server) : API REST + planificateur interne."""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import re
import signal
import sys

from aiohttp import web

from . import __version__
from .accounts import Accounts
from .config import DEFAULT_CONF, load
from .controller import Controller
from .security import SecretBox
from .store import Store
from .web import make_app

LOG = logging.getLogger("mapac")
_SECRET_RE = re.compile(r'("?(?:pwd|password|token|secret|ar\.authToken)"?\s*[:=]\s*)("[^"]*"|\S+)', re.IGNORECASE)


class RedactFilter(logging.Filter):
    """Ceinture et bretelles : masque tout ce qui ressemble à un secret dans les journaux."""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        red = _SECRET_RE.sub(r"\1***", msg)
        if red != msg:
            record.msg, record.args = red, ()
        return True


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    handler.addFilter(RedactFilter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)


async def scheduler_loop(ctl: Controller, stop: asyncio.Event) -> None:
    LOG.info("Planificateur démarré (rattrapage du palier en cours si besoin)")
    while not stop.is_set():
        try:
            wait = await ctl.tick()
        except Exception:  # noqa: BLE001
            LOG.exception("Erreur du planificateur")
            wait = 60.0
        ctl.wake.clear()
        wait = max(1.0, min(wait or 300.0, 300.0))
        waiters = [asyncio.ensure_future(ctl.wake.wait()), asyncio.ensure_future(stop.wait())]
        done, pending = await asyncio.wait(waiters, timeout=wait, return_when=asyncio.FIRST_COMPLETED)
        for t in pending:
            t.cancel()


def open_all(conf_path: str):
    cfg = load(conf_path)
    os.makedirs(cfg.data_dir, exist_ok=True)
    store = Store(cfg.db_path)
    box = SecretBox(cfg.key_path)
    return cfg, store, box


async def run(conf_path: str) -> None:
    cfg, store, box = open_all(conf_path)
    accounts = Accounts(store, cfg.session_days)
    if not accounts.initialized():
        LOG.error("Serveur non initialisé : lance « sudo mapac-admin init » (affiche le jeton d'appairage "
                  "et le compte super admin).")
    ctl = Controller(cfg, store, box)
    app = make_app(ctl, accounts, cfg.trust_proxy, list(cfg.trusted_proxies))
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, cfg.listen, cfg.port)
    await site.start()
    LOG.info("Ma PAC %s : API sur http://%s:%s (à publier en HTTPS via le reverse proxy)", __version__, cfg.listen, cfg.port)
    if cfg.listen not in ("127.0.0.1", "::1", "localhost"):
        LOG.warning("Écoute sur %s : n'ouvre le port %s qu'à l'IP du reverse proxy (pare-feu) ; proxys de confiance : %s",
                    cfg.listen, cfg.port, ", ".join(cfg.trusted_proxies))
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass
    sched = asyncio.ensure_future(scheduler_loop(ctl, stop))
    await stop.wait()
    sched.cancel()
    await runner.cleanup()
    store.close()
    LOG.info("Arrêt propre")


def main() -> None:
    ap = argparse.ArgumentParser(prog="mapac-server", description="Serveur Ma PAC")
    ap.add_argument("--config", default=os.environ.get("MAPAC_CONFIG", DEFAULT_CONF))
    ap.add_argument("--log-level", default=os.environ.get("MAPAC_LOG_LEVEL", "INFO"))
    args = ap.parse_args()
    setup_logging(args.log_level.upper())
    asyncio.run(run(args.config))


if __name__ == "__main__":
    main()
