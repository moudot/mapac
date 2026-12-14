from datetime import datetime
from zoneinfo import ZoneInfo

from conftest import Clock
from mapac_server.accounts import Accounts
from mapac_server.config import Config
from mapac_server.controller import Controller
from mapac_server.security import SecretBox
from mapac_server.store import Store

TZ = ZoneInfo("Europe/Paris")


def ts(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=TZ).timestamp()


def make(tmp_path, fake, t=None):
    clock = Clock(t or ts(2026, 12, 7, 5, 0))  # lundi 05:00
    cfg = Config(data_dir=str(tmp_path), api_url=fake.url if fake else "http://127.0.0.1:9/", verify_delay_s=5)
    store = Store(cfg.db_path)
    box = SecretBox(cfg.key_path)
    ctl = Controller(cfg, store, box, clock=clock, sleep=clock.sleep)
    return ctl, clock, Accounts(store, clock=clock)


SEMAINE = {"name": "Semaine", "enabled": True, "days": [1, 2, 3, 4, 5],
           "plages": [{"start": 390, "end": 480, "temp": 20.5}, {"start": 1020, "end": 1320, "temp": 21.0},
                      {"start": 1320, "end": 1380, "temp": 19.0}]}
