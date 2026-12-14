package fr.mapac.app

import android.app.Application
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.core.app.ApplicationProvider
import fr.mapac.app.net.ApiClient
import fr.mapac.app.net.Credentials
import fr.mapac.app.store.MemoryVault
import fr.mapac.app.store.Vault
import fr.mapac.app.ui.*
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assume
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File

/**
 * Parcours réel contre un vrai serveur Ma PAC (variables MAPAC_LIVE_PORT et MAPAC_LIVE_CREDS), jamais l'API Ariston.
 * Appairage -> connexion -> changement de mot de passe obligatoire -> panel -> tous les onglets.
 */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w400dp-h860dp-xhdpi")
class LiveFlowTest {
    @get:Rule val rule = createComposeRule()

    private val seen = mutableListOf<String>()
    private fun await(vm: AppVm, cond: () -> Boolean) {
        val end = System.currentTimeMillis() + 20000
        while (!cond()) {
            vm.message?.let { if (it !in seen) { seen += it; println("LIVE: message « $it »") } }
            org.robolectric.shadows.ShadowLooper.idleMainLooper()
            rule.mainClock.advanceTimeBy(50)
            Thread.sleep(30)
            if (System.currentTimeMillis() > end) error("Délai dépassé : screen=${vm.screen} busy=${vm.busy} message=${vm.message}")
        }
    }

    @Test fun fullFirstLoginFlow() {
        Thread.setDefaultUncaughtExceptionHandler { _, e -> println("LIVE: CRASH " + e.stackTraceToString().take(1800)) }
        val port = System.getenv("MAPAC_LIVE_PORT"); val credsFile = System.getenv("MAPAC_LIVE_CREDS")
        Assume.assumeTrue(port != null && credsFile != null)
        val c = Json.parseToJsonElement(File(credsFile!!).readText()).jsonObject
        val url = "http://127.0.0.1:$port"
        val vault = MemoryVault().also { it.put(Vault.URL, url) }
        val api = ApiClient({ Credentials(url) })
        val pair = runBlocking { api.pair(c["token"]!!.jsonPrimitive.content, "Robolectric") }
        vault.put(Vault.DEVICE_ID, pair.deviceId); vault.put(Vault.DEVICE_SECRET, pair.deviceSecret)

        val app = ApplicationProvider.getApplicationContext<Application>()
        try { androidx.work.WorkManager.initialize(app, androidx.work.Configuration.Builder().build()) } catch (_: Throwable) { }
        try { fr.mapac.app.work.AlertWorker.schedule(app); println("LIVE: schedule OK") } catch (e: Throwable) { println("LIVE: schedule KO " + e.stackTraceToString().take(1500)) }
        val vm = AppVm(app, vault)
        rule.setContent { MaPacTheme { AppRoot(vm) } }
        await(vm) { vm.screen == Screen.Login }
        vm.login(c["user"]!!.jsonPrimitive.content, c["pw"]!!.jsonPrimitive.content)
        val mustChange = c["must_change"]?.jsonPrimitive?.content != "false"
        await(vm) { vm.screen == Screen.ChangePassword || vm.screen == Screen.Panel }
        rule.waitForIdle()
        println("LIVE: après login -> ${vm.screen}")
        if (vm.screen == Screen.ChangePassword) {
            val np = "Nouveau-Pass-9!" + port
            vm.changePassword(c["pw"]!!.jsonPrimitive.content, np, np)
            await(vm) { vm.screen == Screen.Panel }
        }
        await(vm) { vm.status != null }
        rule.waitForIdle()
        println("LIVE: panel, configured=${vm.status?.aristonConfigured}")
        for (tab in listOf("Scénarios", "Conso", "Réglages", "Accueil")) {
            rule.onNodeWithText(tab).performClick()
            await(vm) { !vm.busy }
            Thread.sleep(300); rule.waitForIdle()
            println("LIVE: onglet $tab OK")
        }
        for (page in listOf("tariffs", "ariston", "users", "devices")) {
            vm.tab = 3; vm.adminPage = page
            await(vm) { !vm.busy }; Thread.sleep(300); rule.waitForIdle()
            println("LIVE: page admin $page OK")
        }
        vm.adminPage = null
        println("LIVE: message=${vm.message}")
    }
}
