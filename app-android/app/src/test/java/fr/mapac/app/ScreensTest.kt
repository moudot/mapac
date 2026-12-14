package fr.mapac.app

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.unit.dp
import com.github.takahirom.roborazzi.captureRoboImage
import fr.mapac.app.net.*
import fr.mapac.app.ui.*
import org.junit.Assume
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File

/** Captures d'écran (Roborazzi), lancées seulement avec -Pscreens=true. Données fictives, aucun réseau. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [35], qualifiers = "w400dp-h860dp-xhdpi")
class ScreensTest {
    @get:Rule val rule = createComposeRule()

    @Before fun gate() = Assume.assumeTrue(System.getProperty("mapac.screens") == "true")

    private fun shot(name: String, dark: Boolean, content: @Composable () -> Unit) {
        rule.setContent { MaPacTheme(dark) { content() } }
        rule.waitForIdle()
        rule.onRoot().captureRoboImage(File(System.getProperty("mapac.screens.out"), "$name.png").path)
    }

    private val now = System.currentTimeMillis() / 1000.0
    private val status = Status(
        aristonConfigured = true, installation = Installation("GW", "Maison", listOf(Zone(1, "Zone 1")), 1),
        state = StateDto(at = now, measured = 19.6, desired = 20.0, comfort = 20.0, comfortMin = 5.0, comfortMax = 35.0, comfortStep = 0.5,
            pressure = 1.6, outside = 6.5, zoneModeText = "programmé", plantModeText = "Hiver", dhw = 50.0, dhwStorage = 48.5),
        effective = Effective(20.0, "scenario", now + 5400, 17.0),
        power = Power(off = false, heating = true, dhw = true, plantMode = 1, plantModeText = "Hiver (chauffage + eau chaude)",
            combinations = mapOf("chauffage+eau_chaude" to true, "chauffage+sans_eau_chaude" to true, "sans_chauffage+eau_chaude" to true,
                "sans_chauffage+sans_eau_chaude" to true)),
    )

    private val week = Scenario(id = 1, name = "Semaine en télétravail", schedule = buildMap {
        for (d in 1..5) put("$d", listOf(Plage(390, 510, 20.0), Plage(510, 1050, 19.0), Plage(1050, 1350, 21.0)))
        put("6", listOf(Plage(480, 1380, 21.0)))
        put("7", listOf(Plage(540, 1320, 20.5)))
    })

    @Test fun accueilClair() = shot("accueil_clair", false) {
        PanelFrame(tabsFor(true), 0, {}) { HomeContent("Camille", status, isAdmin = true, isSuper = true, busy = false, act = HomeActions()) }
    }

    @Test fun accueilSombre() = shot("accueil_sombre", true) {
        PanelFrame(tabsFor(true), 0, {}) { HomeContent("Camille", status.copy(power = status.power.copy(dhw = false, plantMode = 2,
            plantModeText = "Chauffage seul")), isAdmin = true, isSuper = true, busy = false, act = HomeActions()) }
    }

    @Test @Config(qualifiers = "w400dp-h1300dp-xhdpi")
    fun scenarioClair() = shot("scenario_jours_clair", false) {
        PanelFrame(tabsFor(true), 1, {}) { ScenarioEditor(week, startDay = 6, onBack = {}, onSave = {}) }
    }

    @Test @Config(qualifiers = "w400dp-h2200dp-xhdpi")
    fun offreSombre() = shot("offre_sombre", true) {
        val offer = Tariff(1, "Happy heure verte", "2026-11-01", 15.65, mapOf(
            "pleines" to Category(0.2516),
            "creuses" to Category(0.1828, listOf(TPlage(listOf(1, 2, 3, 4, 5), "23:00", "07:00"))),
            "vertes" to Category(0.1296, listOf(TPlage(listOf(6, 7), "23:00", "07:00"), TPlage(listOf(6, 7), "11:00", "15:00")))))
        PanelFrame(tabsFor(true), 3, {}) { TariffEditor(offer, onBack = {}, onSave = {}) }
    }

    @Test @Config(qualifiers = "w560dp-h240dp-xhdpi")
    fun logo() = shot("logo", false) {
        Row(Modifier.fillMaxSize().background(Color(0xFFF4F5FA)).padding(20.dp), horizontalArrangement = Arrangement.spacedBy(28.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Layers(Modifier.size(160.dp).clip(CircleShape))
            Layers(Modifier.size(140.dp).clip(RoundedCornerShape(38.dp)))
            Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Box(Modifier.size(120.dp).clip(CircleShape).background(Color(0xFF2B2B44))) {
                    Image(painterResource(R.drawable.ic_launcher_monochrome), null, Modifier.fillMaxSize(), colorFilter = ColorFilter.tint(Color(0xFFD9D9FF)))
                }
                Text("monochrome")
            }
        }
    }

    @Composable private fun Layers(m: Modifier) = Box(m) {
        Image(painterResource(R.drawable.ic_launcher_background), null, Modifier.fillMaxSize())
        Image(painterResource(R.drawable.ic_launcher_foreground), null, Modifier.fillMaxSize())
    }
}
