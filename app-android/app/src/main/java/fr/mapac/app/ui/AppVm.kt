package fr.mapac.app.ui

import android.app.Application
import android.os.Build
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import fr.mapac.app.net.ApiClient
import fr.mapac.app.net.ApiError
import fr.mapac.app.net.Credentials
import fr.mapac.app.net.ServerUrl
import fr.mapac.app.net.Status
import fr.mapac.app.net.UserDto
import fr.mapac.app.store.KeystoreVault
import fr.mapac.app.store.Vault
import fr.mapac.app.work.AlertWorker
import fr.mapac.app.crash.CrashReporter
import fr.mapac.app.net.Versions
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

enum class Screen { Loading, Setup, Login, ChangePassword, Panel }

class AppVm @JvmOverloads constructor(app: Application, private val vault: Vault = KeystoreVault(app)) : AndroidViewModel(app) {
    val api = ApiClient({ creds() })

    var screen by mutableStateOf(Screen.Loading); private set
    var user by mutableStateOf<UserDto?>(null); private set
    var status by mutableStateOf<Status?>(null); private set
    var busy by mutableStateOf(false); private set
    var message by mutableStateOf<String?>(null)
    var adminPage by mutableStateOf<String?>(null)
    var serverVersion by mutableStateOf<String?>(null); private set
    /** Message d'erreur du dernier chargement de l'accueil (null = pas d'erreur). */
    var statusError by mutableStateOf<String?>(null); private set
    /** Serveur plus ancien que 1.2.0 : l'appli reste utilisable en lecture, sans modifier scénarios, offres ni marche/arrêt. */
    val outdated get() = Versions.isOlder(serverVersion)
    var tab by mutableStateOf(0)
    val serverUrl get() = vault.get(Vault.URL).orEmpty()

    private fun creds() = Credentials(vault.get(Vault.URL).orEmpty(), vault.get(Vault.DEVICE_ID),
        vault.get(Vault.DEVICE_SECRET), vault.get(Vault.TOKEN))

    init {
        viewModelScope.launch {
            screen = when {
                vault.get(Vault.URL) == null || vault.get(Vault.DEVICE_ID) == null -> Screen.Setup
                vault.get(Vault.TOKEN) == null -> Screen.Login
                else -> try {
                    val u = api.me(); user = u
                    checkServer()
                    if (u.mustChange) Screen.ChangePassword else { AlertWorker.schedule(getApplication()); Screen.Panel }
                } catch (e: CancellationException) { throw e }
                catch (e: Exception) {
                    if (e is ApiError && e.code != 0) { handle(e); if (screen == Screen.Loading) Screen.Login else screen }
                    else { message = e.message; Screen.Login }
                }
            }
        }
    }

    private fun track(what: String) { CrashReporter.context = "Écran : $what · serveur : ${serverVersion ?: "?"}" }

    private fun handle(e: ApiError) {
        if (e.code == 401) {
            if (e.message?.startsWith("Appareil") == true) {
                vault.put(Vault.DEVICE_ID, null); vault.put(Vault.DEVICE_SECRET, null); vault.put(Vault.TOKEN, null)
                screen = Screen.Setup
            } else {
                vault.put(Vault.TOKEN, null)
                screen = Screen.Login
            }
            AlertWorker.cancel(getApplication())
        }
        message = e.message
    }

    /** Appel réseau avec gestion d'erreur commune ; renvoie null en cas d'échec (message affiché). */
    suspend fun <T> call(block: suspend ApiClient.() -> T): T? {
        busy = true
        return try { api.block() } catch (e: ApiError) { handle(e); null }
        catch (e: CancellationException) { throw e }
        catch (e: Exception) { message = "Erreur inattendue (${e.javaClass.simpleName})."; null }
        finally { busy = false }
    }

    fun launch(ok: String? = null, block: suspend ApiClient.() -> Unit) = viewModelScope.launch {
        if (call(block) != null && ok != null) message = ok
    }

    /** 1.2.9 : relit la PAC (POST /refresh, limité à 1/min côté serveur sauf « force ») avant de lire l'état,
     *  pour ne plus afficher une consigne périmée (changement fait depuis l'appli Ariston, palier passé). */
    fun refreshStatus(force: Boolean = false) = viewModelScope.launch {
        if (status?.aristonConfigured != false) {
            // échec de relecture (429, PAC injoignable…) : on affiche le dernier état connu, sans message sauf demande explicite
            val saved = message
            call { refresh() }
            if (!force) message = saved
        }
        val r = call { status() }
        if (r != null) { status = r; statusError = null } else if (status == null) statusError = message ?: "Impossible de charger l'accueil."
        track("accueil")
    }

    fun retryStatus() { statusError = null; refreshStatus() }

    /** Lit la version du serveur (sans authentification). */
    fun checkServer() = viewModelScope.launch { serverVersion = runCatching { api.serverVersion() }.getOrNull() }

    fun pair(domain: String, token: String) = viewModelScope.launch {
        val url = try { ServerUrl.normalize(domain) } catch (e: ServerUrl.Invalid) { message = e.message; return@launch }
        if (token.isBlank()) { message = "Saisis le jeton d'appairage."; return@launch }
        vault.put(Vault.URL, url); vault.put(Vault.DEVICE_ID, null); vault.put(Vault.DEVICE_SECRET, null); vault.put(Vault.TOKEN, null)
        call { pair(token.trim(), "${Build.MANUFACTURER} ${Build.MODEL}".trim().take(60)) }?.let {
            vault.put(Vault.DEVICE_ID, it.deviceId); vault.put(Vault.DEVICE_SECRET, it.deviceSecret)
            message = "Appareil appairé."
            screen = Screen.Login
        }
    }

    fun login(username: String, password: String) = viewModelScope.launch {
        call { login(username.trim(), password) }?.let {
            try { vault.put(Vault.TOKEN, it.token) } catch (e: Exception) {
                message = "Impossible d'enregistrer la session de façon sécurisée sur ce téléphone."; return@launch
            }
            user = it.user
            screen = if (it.user.mustChange) Screen.ChangePassword else afterLogin()
        }
    }

    private fun afterLogin(): Screen {
        AlertWorker.schedule(getApplication())
        checkServer()
        refreshStatus()
        return Screen.Panel
    }

    fun changePassword(old: String, new: String, confirm: String) = viewModelScope.launch {
        if (new != confirm) { message = "Les deux mots de passe ne correspondent pas."; return@launch }
        if (call { changePassword(old, new) } != null) {
            user = call { me() } ?: user?.copy(mustChange = false)
            message = "Mot de passe changé."
            screen = afterLogin()
        }
    }

    fun logout() = viewModelScope.launch {
        runCatching { api.logout() }
        vault.put(Vault.TOKEN, null)
        AlertWorker.cancel(getApplication())
        user = null; status = null; tab = 0; adminPage = null
        screen = Screen.Login
    }

    fun forgetServer() {
        vault.clear()
        AlertWorker.cancel(getApplication())
        user = null; status = null
        screen = Screen.Setup
    }
}
