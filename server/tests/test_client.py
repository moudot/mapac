import logging
import time

import pytest

from conftest import Clock
from fake_ariston import GW, FakeAriston
from mapac_server.ariston_client import AristonClient, AuthError, BreakerState, RateLimited


async def _client(fake, clock=None, **kw):
    clock = clock or Clock(time.time())
    return AristonClient(fake.usr, fake.pwd, api_url=fake.url, clock=clock, sleep=clock.sleep, **kw), clock


def test_login_plants_features_items(run):
    async def go():
        fake = await FakeAriston().start()
        try:
            c, _ = await _client(fake)
            plants = await c.plants()
            assert [p["sys"] for p in plants] == [3, 4]
            feats = await c.features(GW)
            items = await c.get_items(GW, feats, [1])
            ids = {(i["id"], i["zone"]) for i in items}
            assert ("HeatingCircuitPressure", 0) in ids and ("ZoneDesiredTemp", 1) in ids
            assert fake.count("accounts/login") == 1  # jeton réutilisé
            method, path, body = fake.calls[-1]
            assert path == f"remote/dataItems/{GW}/get?umsys=si" and body["useCache"] is False
            assert {"id": "ZoneMode", "zn": 1} in body["items"]
        finally:
            await fake.close()
    run(go())


def test_set_item_body(run):
    async def go():
        fake = await FakeAriston().start()
        try:
            c, _ = await _client(fake)
            ok = await c.set_item(GW, {"zones": []}, "ZoneComfortTemp", 1, 21.5, 19.0)
            assert ok
            _, path, body = fake.calls[-1]
            assert path == f"remote/dataItems/{GW}/set?umsys=si"
            assert body["items"] == [{"id": "ZoneComfortTemp", "prevValue": 19.0, "value": 21.5, "zone": 1}]
        finally:
            await fake.close()
    run(go())


def test_405_triggers_exactly_one_relogin(run):
    async def go():
        fake = await FakeAriston().start()
        try:
            c, _ = await _client(fake)
            await c.plants()
            fake.expire_tokens()
            await c.plants()
            assert fake.count("accounts/login") == 2
            # 405 persistant : une seule reconnexion puis erreur
            fake.force(405)  # réponse à la requête
            fake.force(200, '{"token": "tokX"}')  # login
            fake.force(405)  # rejeu
            with pytest.raises(AuthError):
                await c.plants()
        finally:
            await fake.close()
    run(go())


def test_429_breaker_respects_n_seconds_without_network(run):
    async def go():
        fake = await FakeAriston().start()
        try:
            saved = []
            c, clock = await _client(fake, on_breaker_change=lambda b: saved.append(b.blocked_until))
            await c.plants()
            fake.force(429, "Requests are blocked for 120 seconds")
            with pytest.raises(RateLimited) as ei:
                await c.plants()
            assert 119 <= ei.value.retry_after <= 122
            n = len(fake.calls)
            clock.t += 60
            with pytest.raises(RateLimited):
                await c.plants()  # toujours bloqué : aucune requête envoyée
            assert len(fake.calls) == n
            clock.t += 70
            await c.plants()
            assert len(fake.calls) == n + 1
            assert saved, "le disjoncteur est persisté"
        finally:
            await fake.close()
    run(go())


def test_429_without_duration_uses_growing_cooldown_and_retry_after(run):
    async def go():
        fake = await FakeAriston().start()
        try:
            c, clock = await _client(fake)
            await c.plants()
            fake.force(429, "Too many")
            with pytest.raises(RateLimited) as e1:
                await c.plants()
            assert 59 <= e1.value.retry_after <= 61
            clock.t += 61
            fake.force(429, "Too many")
            with pytest.raises(RateLimited) as e2:
                await c.plants()
            assert 119 <= e2.value.retry_after <= 121
            clock.t += 121
            fake.force(429, "", {"Retry-After": "30"})
            with pytest.raises(RateLimited) as e3:
                await c.plants()
            assert 30 <= e3.value.retry_after <= 32
        finally:
            await fake.close()
    run(go())


def test_bad_credentials_and_breaker_state_restored(run):
    async def go():
        fake = await FakeAriston().start()
        try:
            c = AristonClient(fake.usr, "faux", api_url=fake.url)
            with pytest.raises(AuthError):
                await c.login()
            clock = Clock(1000.0)
            c2 = AristonClient(fake.usr, fake.pwd, api_url=fake.url, clock=clock, sleep=clock.sleep,
                               breaker=BreakerState(blocked_until=1500.0))
            with pytest.raises(RateLimited):
                await c2.plants()
            assert fake.calls[-1][1] == "accounts/login" and len(fake.calls) == 1
        finally:
            await fake.close()
    run(go())


def test_secrets_never_logged(run, caplog):
    async def go():
        fake = await FakeAriston().start()
        try:
            c, _ = await _client(fake)
            await c.plants()
            fake.expire_tokens()
            await c.plants()
            fake.force(429, "Requests are blocked for 5 seconds")
            with pytest.raises(RateLimited):
                await c.plants()
        finally:
            await fake.close()
    caplog.set_level(logging.DEBUG)
    run(go())
    text = caplog.text + repr(AristonClient("u", "p"))
    assert "S3cret-Ariston!" not in text and "tok0001" not in text and "utilisateur@example.org" not in text
