package fr.mapac.app

import androidx.compose.foundation.layout.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onRoot
import com.github.takahirom.roborazzi.captureRoboImage
import fr.mapac.app.net.*
import fr.mapac.app.ui.*
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File
import java.time.LocalDate

/** Cas réel du 11/12/2026 : réponses du serveur (simulateur) avec l'offre « Happy heure verte »
 *  (creuses 00:00–06:00, vertes 13:00–15:00, tous les jours). */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [35], qualifiers = "w400dp-h1800dp-xhdpi")
class ReplayTest {
    @get:Rule val rule = createComposeRule()
    private val json = Json { ignoreUnknownKeys = true; encodeDefaults = true; explicitNulls = true; isLenient = true; coerceInputValues = true }
    private fun r(n: String) = javaClass.classLoader!!.getResource("replay/$n")!!.readText()

    private fun expected(h: Int) = when (h) { in 0..5 -> "creuses"; 13, 14 -> "vertes"; else -> "pleines" }

    @Test fun categorieDeChaqueHeureEtAxe() {
        val e = json.decodeFromString<ElecDay>(r("elec.json"))
        val c = json.decodeFromString<CostDay>(r("cost.json"))
        val m = json.decodeFromString<CostMonth>(r("month.json"))
        val y = json.decodeFromString<CostYear>(r("year.json"))
        // Même association que ConsoContent : catégorie par libellé local « HH:00 », barre = heure locale
        val catByHour = c.hours.associate { it.local to it.category }
        val slots = Fmt.hourSlots(e.hours.map { it.local to it.kwh })
        for (h in 0..23) if (h < 20) assertEquals("heure $h", expected(h), catByHour["%02d:00".format(h)]) else assertEquals("heure future $h absente", null, catByHour["%02d:00".format(h)])
        assertEquals(24, slots.size)
        // Bloc « Coût par catégorie » (jour) : ventilation cohérente avec les catégories horaires
        val kwh = HashMap<String, Double>()
        c.hours.forEach { hh -> hh.categories.forEach { (k, v) -> kwh[k] = (kwh[k] ?: 0.0) + v.kwh } }
        for (k in listOf("pleines", "creuses", "vertes")) assertEquals(k, kwh[k] ?: 0.0, c.byCategory[k]!!.kwh, 1e-3)

        rule.setContent { MaPacTheme(true) { Column(Modifier.fillMaxSize()) {
            ConsoContent(LocalDate.of(2026, 12, 11), e, c, m, y, {}, {}, reading = false) } } }
        rule.waitForIdle()
        val out = File("/workspace/replay1112/conso_127.png")
        rule.onRoot().captureRoboImage(out.path)
    }
}
