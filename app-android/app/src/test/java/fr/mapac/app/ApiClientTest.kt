package fr.mapac.app

import fr.mapac.app.net.ApiClient
import fr.mapac.app.net.ApiError
import fr.mapac.app.net.Credentials
import fr.mapac.app.net.Category
import fr.mapac.app.net.Plage
import fr.mapac.app.net.Scenario
import fr.mapac.app.net.TPlage
import fr.mapac.app.net.Tariff
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Test

/** Réponses calquées sur le serveur mapac-server 1.1.0 (tests pytest côté serveur). */
class ApiClientTest {
    private lateinit var srv: MockWebServer
    private var creds = Credentials("")

    @Before fun up() { srv = MockWebServer(); srv.start(); creds = Credentials(srv.url("/").toString()) }
    @After fun down() = srv.shutdown()

    private fun api() = ApiClient({ creds })
    private fun reply(code: Int, body: String) = srv.enqueue(MockResponse().setResponseCode(code).setBody(body).setHeader("Content-Type", "application/json"))

    @Test fun pairThenAuthenticatedHeaders() = runTest {
        reply(201, """{"device_id":"dev1","device_secret":"sec1"}""")
        val p = api().pair("JETON", "Pixel")
        val r1 = srv.takeRequest()
        assertEquals("/api/v1/pair", r1.path)
        assertNull(r1.getHeader("Authorization"))
        assertEquals("JETON", Json.parseToJsonElement(r1.body.readUtf8()).jsonObject["token"]!!.jsonPrimitive.content)
        creds = creds.copy(deviceId = p.deviceId, deviceSecret = p.deviceSecret, token = "SESSION")
        reply(200, """{"ariston_configured": false, "settings": {"default_temp": 17.0, "pressure_min": 1.0, "pressure_max": 2.5,
            "pressure_interval_min": 15, "energy_enabled": true}, "power": {"off": false, "scope": null},
            "rate_limit": {"blocked_until": null}, "overlaps": [], "unknown_field": 1}""")
        val st = api().status()
        assertFalse(st.aristonConfigured)
        val r2 = srv.takeRequest()
        assertEquals("dev1", r2.getHeader("X-Device-Id"))
        assertEquals("sec1", r2.getHeader("X-Device-Secret"))
        assertEquals("Bearer SESSION", r2.getHeader("Authorization"))
        assertFalse(creds.toString().contains("sec1") || creds.toString().contains("SESSION"))  // jamais de secret dans les logs
    }

    @Test fun loginWithForcedPasswordChange() = runTest {
        reply(200, """{"token":"t","expires_at":1.0,"user":{"id":1,"username":"superadmin","role":"superadmin","disabled":false,"must_change_password":true}}""")
        val l = api().login("superadmin", "x")
        assertTrue(l.user.mustChange && l.user.isSuper && l.user.isAdmin)
    }

    @Test fun serverErrorsAreReadable() = runTest {
        reply(403, """{"error": "Change d'abord ton mot de passe."}""")
        try { api().status(); fail() } catch (e: ApiError) { assertEquals(403, e.code); assertEquals("Change d'abord ton mot de passe.", e.message) }
        reply(401, """{"error": "Session expirée : reconnecte-toi."}""")
        try { api().scenarios(); fail() } catch (e: ApiError) { assertTrue(e.sessionExpired) }
        reply(502, "<html>Bad gateway</html>")
        try { api().status(); fail() } catch (e: ApiError) { assertEquals("Erreur du serveur (HTTP 502).", e.message) }
    }

    @Test fun costsNotConfiguredAndEstimatedHours() = runTest {
        reply(200, """{"configured": false, "message": "tarif non configuré"}""")
        val c = api().costMonth("2026-12")
        assertFalse(c.configured); assertEquals("tarif non configuré", c.message)
        assertEquals("/api/v1/cost/month?month=2026-12", srv.takeRequest().path)
        reply(200, """{"date":"2026-12-07","unit":"kWh","hours":[{"start":1765080000,"local":"05:00","kwh":1.1,"chauffage_kwh":0.9,
            "ecs_kwh":0.2,"estimated":true,"method":"50_50+prorata_thermique"}],"total_kwh":1.1,"estimated":true,"note":"n"}""")
        val e = api().electricity("2026-12-07")
        assertTrue(e.hours[0].estimated); assertEquals(1.1, e.totalKwh, 1e-9)
        reply(200, """{"configured": true, "year": 2026, "months": [{"month":"2026-01","kwh":0,"energy_eur":0,"subscription_eur":null,
            "total_eur":0,"kwh_without_tariff":0,"estimated":false}], "kwh": 0, "energy_eur": 0, "subscription_eur": 0, "total_eur": 0}""")
        val y = api().costYear(2026)
        assertNull(y.months[0].subscriptionEur)
    }

    @Test fun offerIsSentInServerFormat() = runTest {
        reply(201, """{"tariff":{"id":3,"name":"Happy heure verte","effective_from":"2026-01-01","subscription_month_eur":null,
            "categories":{"pleines":{"price_eur_kwh":0.3,"plages":[]},"vertes":{"price_eur_kwh":0.1,
            "plages":[{"days":[6,7],"start":"00:00","end":"00:00"}]}},"needs_review":false}}""")
        val t = api().saveTariff(Tariff(name = "Happy heure verte", effectiveFrom = "2026-01-01", categories = mapOf(
            "pleines" to Category(0.3), "vertes" to Category(0.1, listOf(TPlage(listOf(6, 7), "00:00", "00:00"))))))
        assertEquals(3, t.id); assertEquals(listOf(6, 7), t.categories["vertes"]!!.plages[0].days)
        val r = srv.takeRequest()
        assertEquals("POST", r.method); assertEquals("/api/v1/admin/tariffs", r.path)
        val body = Json.parseToJsonElement(r.body.readUtf8()).jsonObject
        val cats = body["categories"]!!.jsonObject
        assertEquals("0.3", cats["pleines"]!!.jsonObject["price_eur_kwh"]!!.jsonPrimitive.content)
        assertEquals("00:00", cats["vertes"]!!.jsonObject["plages"]!!.jsonArray[0].jsonObject["start"]!!.jsonPrimitive.content)
        assertEquals("null", body["subscription_month_eur"].toString())
        reply(200, """{"tariff":{"id":3,"name":"Offre 2","effective_from":"2026-01-01","categories":{}}}""")
        api().saveTariff(t.copy(name = "Offre 2"))
        assertEquals("PUT /api/v1/admin/tariffs/3", srv.takeRequest().let { "${it.method} ${it.path}" })
    }

    @Test fun costsByCategoryAreParsed() = runTest {
        reply(200, """{"configured":true,"date":"2026-12-07","offer":"O","hours":[{"start":1,"local":"05:00","kwh":1.0,"eur":0.1,
            "category":"creuses","categories":{"creuses":{"kwh":1.0,"eur":0.1,"price_eur_kwh":0.1}},"estimated":true}],
            "by_category":{"creuses":{"label":"Heures creuses","kwh":1.0,"eur":0.1,"price_eur_kwh":0.1}},"energy_eur":0.1,"kwh":1.0}""")
        val d = api().costDay("2026-12-07")
        assertEquals("Heures creuses", d.byCategory["creuses"]!!.label); assertEquals("creuses", d.hours[0].category)
    }

    @Test fun manualAndPowerPayloads() = runTest {
        reply(200, "{}"); reply(200, "{}"); reply(200, "{}")
        api().manual(21.5, untilNext = false)
        api().setPower(heating = false)
        api().setPower(heating = true, dhw = false)
        val m = Json.parseToJsonElement(srv.takeRequest().body.readUtf8()).jsonObject
        assertEquals("resume", m["until"]!!.jsonPrimitive.content); assertEquals("21.5", m["temp"]!!.jsonPrimitive.content)
        val p = Json.parseToJsonElement(srv.takeRequest().body.readUtf8()).jsonObject
        assertEquals("false", p["heating"]!!.jsonPrimitive.content); assertNull(p["dhw"])
        val p2 = Json.parseToJsonElement(srv.takeRequest().body.readUtf8()).jsonObject
        assertEquals("true", p2["heating"]!!.jsonPrimitive.content); assertEquals("false", p2["dhw"]!!.jsonPrimitive.content)
    }

    @Test fun powerStatusAndDhw() = runTest {
        reply(200, """{"ariston_configured":true,"state":{"dhw":50.0,"dhw_storage":48.5},"power":{"off":false,"heating":true,"dhw":false,
            "plant_mode":2,"combinations":{"chauffage+eau_chaude":true,"chauffage+sans_eau_chaude":false,
            "sans_chauffage+eau_chaude":true,"sans_chauffage+sans_eau_chaude":true}}}""")
        val st = api().status()
        assertTrue(st.power.heating); assertFalse(st.power.dhw); assertEquals(48.5, st.state!!.dhwStorage!!, 1e-9)
        assertFalse(st.power.supports(heating = true, dhw = false)); assertTrue(st.power.supports(heating = false, dhw = true))
    }

    @Test fun scenarioPerDayScheduleAndDuplicate() = runTest {
        reply(201, "{}"); reply(201, "{}")
        api().saveScenario(Scenario(name = "S", schedule = mapOf("6" to listOf(Plage(480, 600, 20.5)), "1" to emptyList())))
        val b = Json.parseToJsonElement(srv.takeRequest().body.readUtf8()).jsonObject
        assertEquals("480", b["schedule"]!!.jsonObject["6"]!!.jsonArray[0].jsonObject["start"]!!.jsonPrimitive.content)
        api().duplicateScenario(4)
        assertEquals("POST /api/v1/scenarios/4/duplicate", srv.takeRequest().let { "${it.method} ${it.path}" })
        reply(200, """{"scenarios":[{"id":1,"name":"S","enabled":true,"days":[7],"schedule":{"7":[{"start":0,"end":60,"temp":18}]}}]}""")
        val sc = api().scenarios().scenarios[0]
        assertEquals(listOf(7), sc.activeDays); assertEquals(18.0, sc.day(7)[0].temp, 1e-9); assertTrue(sc.day(6).isEmpty())
    }

    @Test fun networkFailureIsFriendly() = runTest {
        val c = Credentials("http://127.0.0.1:1/")
        try { ApiClient({ c }).health(); fail() } catch (e: ApiError) { assertEquals(0, e.code) }
    }
}
