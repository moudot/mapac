package fr.mapac.app.net

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.serializer
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import kotlinx.coroutines.CancellationException
import kotlinx.serialization.SerializationException
import java.io.IOException
import java.util.concurrent.TimeUnit

class ApiError(val code: Int, message: String) : Exception(message) {
    val sessionExpired get() = code == 401
}

/** Identité de l'appareil et session courante (jamais journalisées). */
data class Credentials(val baseUrl: String, val deviceId: String? = null, val deviceSecret: String? = null, val token: String? = null) {
    override fun toString() = "Credentials($baseUrl, appareil=${deviceId != null}, session=${token != null})"
}

class ApiClient(
    private val creds: () -> Credentials,
    private val http: OkHttpClient = defaultHttp,
) {
    companion object {
        val json = Json { ignoreUnknownKeys = true; encodeDefaults = true; explicitNulls = true; isLenient = true; coerceInputValues = true }
        private val JSON_TYPE = "application/json; charset=utf-8".toMediaType()
        val defaultHttp: OkHttpClient by lazy {
            OkHttpClient.Builder().connectTimeout(15, TimeUnit.SECONDS).readTimeout(90, TimeUnit.SECONDS).build()
        }
    }

    suspend fun raw(method: String, path: String, body: String? = null): String = withContext(Dispatchers.IO) {
        val c = creds()
        val rb = Request.Builder().url(c.baseUrl.trimEnd('/') + "/api/v1/" + path.trimStart('/'))
        c.deviceId?.let { rb.header("X-Device-Id", it) }
        c.deviceSecret?.let { rb.header("X-Device-Secret", it) }
        c.token?.let { rb.header("Authorization", "Bearer $it") }
        val reqBody = when {
            body != null -> body.toRequestBody(JSON_TYPE)
            method == "POST" || method == "PUT" || method == "PATCH" -> "{}".toRequestBody(JSON_TYPE)
            else -> null
        }
        rb.method(method, reqBody)
        try {
            http.newCall(rb.build()).execute().use { r ->
                val text = r.body?.string().orEmpty()
                if (!r.isSuccessful) {
                    val msg = runCatching { json.decodeFromString(ErrorDto.serializer(), text).error }.getOrNull()
                    throw ApiError(r.code, msg?.ifBlank { null } ?: "Erreur du serveur (HTTP ${r.code}).")
                }
                text
            }
        } catch (e: IOException) {
            throw ApiError(0, "Serveur injoignable : vérifie la connexion et l'adresse.")
        } catch (e: ApiError) {
            throw e
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            throw ApiError(0, "Requête impossible (adresse du serveur invalide ?).")
        }
    }

    /**
     * Décodage tolérant : une réponse inattendue devient une erreur lisible (jamais un plantage) qui nomme le point d'accès et
     * donne un court extrait de l'exception, sans secret (jetons et longues chaînes masqués).
     */
    private fun <T> decode(text: String, ser: kotlinx.serialization.DeserializationStrategy<T>, path: String): T = try {
        json.decodeFromString(ser, text)
    } catch (e: Exception) {
        if (e is CancellationException) throw e
        throw ApiError(-1, unreadable(path, e, text))
    }

    private fun unreadable(path: String, e: Exception, text: String): String {
        val head = text.trimStart().take(1)
        val what = if (head != "{" && head != "[") "réponse qui n'est pas du JSON (page d'erreur d'un proxy ?)" else
            (e.javaClass.simpleName + ": " + (e.message ?: "").replace(Regex("\\s+"), " "))
        return "Réponse illisible de /" + path.substringBefore('?') + " – " + fr.mapac.app.crash.CrashReporter.sanitize(what).take(220)
    }

    private suspend inline fun <reified T> get(path: String): T = decode(raw("GET", path), serializer<T>(), path)
    private suspend inline fun <reified T> send(method: String, path: String, body: JsonObject? = null): T =
        decode(raw(method, path, body?.toString()), serializer<T>(), path)
    private suspend fun sendUnit(method: String, path: String, body: JsonObject? = null) { raw(method, path, body?.toString()) }

    // --- appairage, session ---
    suspend fun health(): String = raw("GET", "health")
    /** Version du serveur (« 1.2.0 »), ou null si la réponse est illisible. */
    suspend fun serverVersion(): String? = runCatching { json.parseToJsonElement(raw("GET", "health")).jsonObject["version"]?.jsonPrimitive?.content }.getOrNull()
    suspend fun pair(token: String, deviceName: String): PairResp =
        send("POST", "pair", buildJsonObject { put("token", token); put("device_name", deviceName) })
    suspend fun login(username: String, password: String): LoginResp =
        send("POST", "auth/login", buildJsonObject { put("username", username); put("password", password) })
    suspend fun me(): UserDto = get<MeResp>("auth/me").user
    suspend fun logout() = sendUnit("POST", "auth/logout")
    suspend fun changePassword(old: String, new: String) =
        sendUnit("POST", "auth/password", buildJsonObject { put("old_password", old); put("new_password", new) })

    // --- pilotage ---
    suspend fun status(): Status = get("status")
    suspend fun refresh(force: Boolean = false) = sendUnit("POST", if (force) "refresh?force=1" else "refresh")
    suspend fun scenarios(): ScenariosResp = get("scenarios")
    suspend fun saveScenario(s: Scenario) {
        val body = json.encodeToJsonElement(Scenario.serializer(), s) as JsonObject
        if (s.id == 0) sendUnit("POST", "scenarios", body) else sendUnit("PUT", "scenarios/${s.id}", body)
    }
    suspend fun deleteScenario(id: Int) = sendUnit("DELETE", "scenarios/$id")
    suspend fun duplicateScenario(id: Int) = sendUnit("POST", "scenarios/$id/duplicate")
    suspend fun updateSettings(values: Map<String, Any>) = sendUnit("PUT", "settings", JsonObject(values.mapValues { (_, v) ->
        when (v) { is Number -> JsonPrimitive(v); is Boolean -> JsonPrimitive(v); else -> JsonPrimitive(v.toString()) }
    }))
    suspend fun manual(temp: Double, untilNext: Boolean) = manualUntil(temp, if (untilNext) "next" else "resume")
    /** until : « next », « resume » ou un horodatage epoch en secondes (serveur 1.2.4, « Jusqu'à… »). */
    suspend fun manualUntil(temp: Double, until: String) =
        sendUnit("POST", "manual", buildJsonObject { put("temp", temp); put("until", until) })
    suspend fun resume() = sendUnit("POST", "resume")
    /** Chauffage et eau chaude indépendants (null = inchangé). */
    suspend fun setPower(heating: Boolean? = null, dhw: Boolean? = null) = sendUnit("POST", "power", buildJsonObject {
        heating?.let { put("heating", it) }; dhw?.let { put("dhw", it) }
    })
    suspend fun alerts(afterId: Long): List<Alert> = get<AlertsResp>("alerts?after_id=$afterId").alerts

    // --- consommation et coûts ---
    suspend fun electricity(date: String): ElecDay = get("electricity/hourly?date=$date")
    /** Relève tout de suite la consommation chez Ariston (serveur 1.2.2). */
    suspend fun refreshEnergy(): EnergyRefreshResp = send("POST", "energy/refresh")
    suspend fun costDay(date: String): CostDay = get("cost/day?date=$date")
    suspend fun costMonth(month: String): CostMonth = get("cost/month?month=$month")
    suspend fun costYear(year: Int): CostYear = get("cost/year?year=$year")

    // --- administration ---
    suspend fun aristonStatus(): AristonStatus = get("admin/ariston")
    suspend fun setAriston(username: String, password: String): AristonStatus =
        send("PUT", "admin/ariston", buildJsonObject { put("username", username); put("password", password) })
    suspend fun testAriston(): AristonStatus = send("POST", "admin/ariston/test")
    suspend fun disconnectAriston(): AristonStatus = send("DELETE", "admin/ariston")
    suspend fun selectInstallation(gw: String) = sendUnit("PUT", "admin/installation", buildJsonObject { put("gw", gw) })
    suspend fun users(): List<UserDto> = get<UsersResp>("admin/users").users
    suspend fun createUser(username: String, password: String, role: String) =
        sendUnit("POST", "admin/users", buildJsonObject { put("username", username); put("password", password); put("role", role) })
    suspend fun updateUser(id: Int, disabled: Boolean? = null, password: String? = null, role: String? = null) =
        sendUnit("PATCH", "admin/users/$id", buildJsonObject {
            disabled?.let { put("disabled", it) }; password?.let { put("password", it) }; role?.let { put("role", it) }
        })
    suspend fun deleteUser(id: Int) = sendUnit("DELETE", "admin/users/$id")
    suspend fun devices(): List<Device> = get<DevicesResp>("admin/devices").devices
    suspend fun revokeDevice(id: String) = sendUnit("PATCH", "admin/devices/$id", buildJsonObject { put("revoked", true) })
    suspend fun deleteDevice(id: String) = sendUnit("DELETE", "admin/devices/$id")
    suspend fun tariffs(): TariffsResp = get("tariffs")
    suspend fun saveTariff(t: Tariff): Tariff {
        val body = json.encodeToJsonElement(Tariff.serializer(), t) as JsonObject
        return if (t.id == 0) send<TariffResp>("POST", "admin/tariffs", body).tariff
        else send<TariffResp>("PUT", "admin/tariffs/${t.id}", body).tariff
    }
    suspend fun deleteTariff(id: Int) = sendUnit("DELETE", "admin/tariffs/$id")
}
