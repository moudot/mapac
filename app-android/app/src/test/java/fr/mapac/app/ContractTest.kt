package fr.mapac.app

import fr.mapac.app.net.ApiClient
import fr.mapac.app.net.Credentials
import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * Test de contrat : les réponses JSON ci-dessous ont été capturées sur de VRAIS serveurs
 * (crashtest/capture.py : 1.2.0 neuf/configuré, 1.1.0 neuf/configuré, 1.1.0 migré en 1.2.0).
 * Chaque endpoint appelé par l'appli est décodé avec les DTO et la config Json réelles.
 */
class ContractTest {
    private val cases = listOf("v120_neuf", "v120_configure", "v110_neuf", "v110_configure", "v110_vers_v120", "v120_ariston_floats")
    private val variants = listOf("", "__manuel", "__chauffage_arrete", "__tout_arrete")

    private fun fixture(case: String, name: String): String? =
        javaClass.getResourceAsStream("/contract/$case/$name.json")?.bufferedReader()?.readText()

    private fun serve(case: String, statusVariant: String): MockWebServer {
        val s = MockWebServer()
        s.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val p = request.path!!.substringBefore('?').removePrefix("/api/v1/")
                val name = when (p) {
                    "health" -> "health"; "auth/me" -> "me"; "status" -> "status$statusVariant"
                    "cost/day" -> "cost_day"; "cost/month" -> "cost_month"; "cost/year" -> "cost_year"
                    "electricity/hourly" -> "electricity"; "admin/ariston" -> "admin_ariston"
                    "admin/users" -> "admin_users"; "admin/devices" -> "admin_devices"
                    else -> p
                }
                val body = fixture(case, name) ?: return MockResponse().setResponseCode(404).setBody("""{"error":"absent $p"}""")
                return MockResponse().setBody(body).setHeader("Content-Type", "application/json")
            }
        }
        s.start()
        return s
    }

    @Test fun toutesLesReponsesReellesSeDecodent() = runTest {
        var n = 0
        for (case in cases) for (v in variants) {
            if (v != "" && fixture(case, "status$v") == null) continue
            val s = serve(case, v)
            try {
                val api = ApiClient({ Credentials(s.url("/").toString(), "d", "s", "t") })
                val ctx = "$case$v"
                val st = api.status()
                assertEquals(ctx, case != "v120_neuf" && case != "v110_neuf", st.aristonConfigured)
                if (v == "__tout_arrete") { assertTrue(ctx, !st.power.heating && (case.startsWith("v110_") || !st.power.dhw)) }
                if (v == "__manuel") assertTrue(ctx, st.override != null)
                api.me(); api.scenarios(); api.tariffs(); api.alerts(0)
                api.electricity("2026-12-11"); api.costDay("2026-12-11"); api.costMonth("2026-12"); api.costYear(2026)
                api.aristonStatus(); api.users(); api.devices(); api.serverVersion()
                n++
            } finally { s.shutdown() }
        }
        assertTrue("fixtures manquantes", n >= 15)
    }

    @Test fun leContratEstPresent() {
        for (case in cases) assertTrue(case, fixture(case, "status") != null)
    }
}
