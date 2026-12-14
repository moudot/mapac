package fr.mapac.app

import fr.mapac.app.net.*
import fr.mapac.app.ui.Fmt
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.io.File

/** Point d'entrée JVM (hors JUnit) pour rejouer le parcours API sur le code minifié par R8. Voir crashtest/. */
object Smoke {
    @JvmStatic fun main(args: Array<String>) {
        val url = "http://127.0.0.1:${args[0]}"
        val c = Json.parseToJsonElement(File(args[1]).readText()).jsonObject
        var creds = Credentials(url)
        val api = ApiClient({ creds })
        runBlocking {
            val p = api.pair(c["token"]!!.jsonPrimitive.content, "smoke")
            creds = creds.copy(deviceId = p.deviceId, deviceSecret = p.deviceSecret)
            val l = api.login(c["user"]!!.jsonPrimitive.content, c["pw"]!!.jsonPrimitive.content)
            creds = creds.copy(token = l.token)
            println("SMOKE login ok user=${l.user.username} must=${l.user.mustChange} admin=${l.user.isAdmin}")
            if (l.user.mustChange) api.changePassword(c["pw"]!!.jsonPrimitive.content, "Nouveau-Pass-9!smoke")
            val st = api.status()
            println("SMOKE status configured=${st.aristonConfigured} power=${st.power} state=${st.state?.measured} settings=${st.settings} overlaps=${st.overlaps.size}")
            println("SMOKE temp=${Fmt.temp(st.state?.measured)} dt=${Fmt.dateTime(st.effective?.nextAt)}")
            val sc = api.scenarios(); println("SMOKE scenarios=${sc.scenarios.size} ${sc.scenarios.firstOrNull()?.activeDays}")
            val e = api.electricity("2026-12-11"); println("SMOKE elec hours=${e.hours.size} total=${e.totalKwh}")
            println("SMOKE costDay=${api.costDay("2026-12-11").configured} month=${api.costMonth("2026-12").configured} year=${api.costYear(2026).configured}")
            val t = api.tariffs(); println("SMOKE tariffs configured=${t.configured} n=${t.tariffs.size} cats=${t.tariffs.firstOrNull()?.categories?.keys}")
            println("SMOKE ariston=${api.aristonStatus().configured} users=${api.users().size} devices=${api.devices().size} alerts=${api.alerts(0).size}")
            runCatching { api.setPower(heating = true) }.onFailure { println("SMOKE setPower: ${it.message}") }
        }
        println("SMOKE OK")
    }
}
