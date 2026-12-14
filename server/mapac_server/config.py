"""Lecture de /etc/mapac/mapac.conf (format INI)."""
from __future__ import annotations

import configparser
import ipaddress
import os
from dataclasses import dataclass

DEFAULT_CONF = "/etc/mapac/mapac.conf"


@dataclass
class Config:
    listen: str = "127.0.0.1"
    port: int = 8765
    data_dir: str = "/var/lib/mapac"
    timezone: str = "Europe/Paris"
    session_days: int = 30
    trust_proxy: bool = True
    trusted_proxies: tuple = ("127.0.0.1", "::1")
    api_url: str = "https://www.ariston-net.remotethermo.com/api/v2/"
    verify_delay_s: float = 5.0
    min_refresh_s: int = 60
    ntfy_url: str = ""
    ntfy_topic: str = ""
    ntfy_token: str = ""
    temperature_interval_min: int = 15

    @property
    def db_path(self) -> str:
        return os.path.join(self.data_dir, "mapac.db")

    @property
    def key_path(self) -> str:
        return os.path.join(self.data_dir, "secret.key")


def load(path: str = DEFAULT_CONF) -> Config:
    cfg = Config()
    cp = configparser.ConfigParser()
    if path and os.path.exists(path):
        cp.read(path, encoding="utf-8")
    s = cp["server"] if cp.has_section("server") else {}
    a = cp["ariston"] if cp.has_section("ariston") else {}
    n = cp["ntfy"] if cp.has_section("ntfy") else {}
    t = cp["tuning"] if cp.has_section("tuning") else {}
    cfg.listen = s.get("listen", cfg.listen)
    cfg.port = int(s.get("port", cfg.port))
    cfg.data_dir = os.environ.get("MAPAC_DATA_DIR", s.get("data_dir", cfg.data_dir))
    cfg.timezone = s.get("timezone", cfg.timezone)
    cfg.session_days = int(s.get("session_days", cfg.session_days))
    cfg.trust_proxy = str(s.get("trust_proxy", "true")).lower() in ("1", "true", "yes", "oui")
    raw = s.get("trusted_proxies", "127.0.0.1, ::1")
    nets = [x for x in raw.replace(",", " ").split() if x]
    for net in nets:
        ipaddress.ip_network(net, strict=False)  # erreur claire au démarrage si l'adresse est invalide
    cfg.trusted_proxies = tuple(nets)
    cfg.api_url = a.get("api_url", cfg.api_url)
    cfg.verify_delay_s = float(t.get("verify_delay_s", cfg.verify_delay_s))
    cfg.min_refresh_s = int(t.get("min_refresh_s", cfg.min_refresh_s))
    cfg.temperature_interval_min = max(5, int(t.get("temperature_interval_min", cfg.temperature_interval_min)))
    cfg.ntfy_url = n.get("url", "").strip().rstrip("/")
    cfg.ntfy_topic = n.get("topic", "").strip()
    cfg.ntfy_token = n.get("token", "").strip()
    return cfg
