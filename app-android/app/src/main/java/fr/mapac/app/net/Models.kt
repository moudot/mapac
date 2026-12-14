@file:UseSerializers(LenientIntSerializer::class)

package fr.mapac.app.net

import kotlinx.serialization.UseSerializers
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable data class ErrorDto(val error: String = "")
@Serializable data class PairResp(@SerialName("device_id") val deviceId: String, @SerialName("device_secret") val deviceSecret: String)
@Serializable data class UserDto(
    val id: Int, val username: String, val role: String, val disabled: Boolean = false,
    @SerialName("must_change_password") val mustChange: Boolean = false,
) {
    val isAdmin get() = role == "superadmin" || role == "admin"
    val isSuper get() = role == "superadmin"
}
@Serializable data class LoginResp(val token: String, @SerialName("expires_at") val expiresAt: Double = 0.0, val user: UserDto)
@Serializable data class MeResp(val user: UserDto)

@Serializable data class Zone(val num: Int, val name: String = "")
@Serializable data class Installation(val gw: String, val name: String? = null, val zones: List<Zone> = emptyList(), val zone: Int? = null)
@Serializable data class StateDto(
    val at: Double? = null, val measured: Double? = null, val desired: Double? = null, val comfort: Double? = null,
    @SerialName("comfort_min") val comfortMin: Double? = null, @SerialName("comfort_max") val comfortMax: Double? = null,
    @SerialName("comfort_step") val comfortStep: Double? = null, val pressure: Double? = null, val outside: Double? = null,
    @SerialName("zone_mode_text") val zoneModeText: String? = null, @SerialName("plant_mode_text") val plantModeText: String? = null,
    @SerialName("plant_off_supported") val plantOffSupported: Boolean = true,
    val dhw: Double? = null, @SerialName("dhw_storage") val dhwStorage: Double? = null,
)
@Serializable data class Settings(
    @SerialName("default_temp") val defaultTemp: Double = 17.0,
    @SerialName("pressure_min") val pressureMin: Double = 1.0,
    @SerialName("pressure_max") val pressureMax: Double = 2.5,
    @SerialName("pressure_interval_min") val pressureIntervalMin: Int = 15,
    @SerialName("energy_enabled") val energyEnabled: Boolean = true,
)
@Serializable data class Effective(val temp: Double? = null, val source: String = "aucun",
                                   @SerialName("next_at") val nextAt: Double? = null, @SerialName("next_temp") val nextTemp: Double? = null)
@Serializable data class OverrideDto(val temp: Double, val until: Double? = null)
@Serializable data class Power(
    val off: Boolean = false, val heating: Boolean = !off, val dhw: Boolean = true,
    @SerialName("plant_mode") val plantMode: Int? = null, @SerialName("plant_mode_text") val plantModeText: String? = null,
    val combinations: Map<String, Boolean> = emptyMap(), val scope: String? = null,
) {
    /** La combinaison (chauffage, eau chaude) est-elle proposée par l'installation ? */
    fun supports(heating: Boolean, dhw: Boolean): Boolean =
        combinations["${if (heating) "chauffage" else "sans_chauffage"}+${if (dhw) "eau_chaude" else "sans_eau_chaude"}"] ?: true
}
@Serializable data class RateLimit(@SerialName("blocked_until") val blockedUntil: Double? = null)
@Serializable data class Overlap(val text: String = "")
@Serializable data class Status(
    @SerialName("ariston_configured") val aristonConfigured: Boolean = false,
    val installation: Installation? = null, val state: StateDto? = null,
    @SerialName("pressure_state") val pressureState: String = "ok",
    val settings: Settings = Settings(), val effective: Effective? = null,
    val override: OverrideDto? = null, val power: Power = Power(),
    @SerialName("next_change_at") val nextChangeAt: Double? = null,
    @SerialName("rate_limit") val rateLimit: RateLimit = RateLimit(),
    val overlaps: List<Overlap> = emptyList(),
)

@Serializable data class Plage(val start: Int, val end: Int, val temp: Double)
@Serializable data class Scenario(val id: Int = 0, val name: String, val enabled: Boolean = true,
                                  val days: List<Int> = emptyList(),
                                  val schedule: Map<String, List<Plage>> = emptyMap()) {
    fun day(d: Int): List<Plage> = schedule[d.toString()].orEmpty()
    val activeDays: List<Int> get() = (1..7).filter { day(it).isNotEmpty() }
}
@Serializable data class ScenariosResp(val scenarios: List<Scenario> = emptyList(), val overlaps: List<Overlap> = emptyList(),
                                       @SerialName("default_temp") val defaultTemp: Double = 17.0)

@Serializable data class ElecHour(val start: Long, val local: String, val kwh: Double,
                                  @SerialName("chauffage_kwh") val chauffage: Double = 0.0,
                                  @SerialName("ecs_kwh") val ecs: Double = 0.0,
                                  val estimated: Boolean = false, val method: String = "")
@Serializable data class ElecDay(val date: String, val hours: List<ElecHour> = emptyList(),
                                 @SerialName("total_kwh") val totalKwh: Double = 0.0,
                                 val estimated: Boolean = false, val note: String = "",
                                 @SerialName("fetched_at") val fetchedAt: Double? = null,
                                 val source: String = "electricity", val label: String? = null) {
    val heat get() = source == "heat"
}
@Serializable data class CatCost(val label: String = "", val kwh: Double = 0.0, val eur: Double = 0.0,
                                 @SerialName("price_eur_kwh") val price: Double? = null)
@Serializable data class CostHour(val start: Long, val local: String, val kwh: Double, val eur: Double? = null,
                                  val category: String? = null, val categories: Map<String, CatCost> = emptyMap())
@Serializable data class CostDayDto(val date: String = "", val kwh: Double = 0.0, val eur: Double = 0.0,
                                    @SerialName("by_category") val byCategory: Map<String, CatCost> = emptyMap())
@Serializable data class CostDay(val configured: Boolean, val message: String? = null, val date: String? = null,
                                 val offer: String? = null, val hours: List<CostHour> = emptyList(),
                                 @SerialName("by_category") val byCategory: Map<String, CatCost> = emptyMap(),
                                 @SerialName("energy_eur") val energyEur: Double = 0.0, val kwh: Double = 0.0,
                                 @SerialName("kwh_without_tariff") val kwhWithoutTariff: Double = 0.0,
                                 val source: String = "electricity") {
    val heat get() = source == "heat"
}
@Serializable data class CostMonth(val configured: Boolean = true, val message: String? = null, val month: String = "",
                                   val kwh: Double = 0.0, @SerialName("energy_eur") val energyEur: Double = 0.0,
                                   @SerialName("subscription_eur") val subscriptionEur: Double? = null,
                                   @SerialName("total_eur") val totalEur: Double = 0.0,
                                   @SerialName("kwh_without_tariff") val kwhWithoutTariff: Double = 0.0,
                                   @SerialName("by_category") val byCategory: Map<String, CatCost> = emptyMap(),
                                   val days: List<CostDayDto> = emptyList(), val source: String = "electricity") {
    val heat get() = source == "heat"
}
@Serializable data class CostYear(val configured: Boolean, val message: String? = null, val year: Int = 0,
                                  val source: String = "electricity",
                                  val months: List<CostMonth> = emptyList(), val kwh: Double = 0.0,
                                  @SerialName("energy_eur") val energyEur: Double = 0.0,
                                  @SerialName("subscription_eur") val subscriptionEur: Double = 0.0,
                                  @SerialName("total_eur") val totalEur: Double = 0.0,
                                  @SerialName("by_category") val byCategory: Map<String, CatCost> = emptyMap()) {
    val heat get() = source == "heat"
}

@Serializable data class TPlage(val days: List<Int> = listOf(1, 2, 3, 4, 5, 6, 7), val start: String, val end: String)
@Serializable data class Category(@SerialName("price_eur_kwh") val price: Double, val plages: List<TPlage> = emptyList())
/** Offre d'électricité : catégories "pleines", "creuses", "vertes". */
@Serializable data class Tariff(val id: Int = 0, val name: String, @SerialName("effective_from") val effectiveFrom: String,
                                @SerialName("subscription_month_eur") val subscription: Double? = null,
                                val categories: Map<String, Category> = emptyMap(),
                                @SerialName("needs_review") val needsReview: Boolean = false)
@Serializable data class TariffsResp(val configured: Boolean = false, val message: String? = null,
                                     @SerialName("current_id") val currentId: Int? = null, val tariffs: List<Tariff> = emptyList())
@Serializable data class TariffResp(val tariff: Tariff)

object Cats {
    val KEYS = listOf("pleines", "creuses", "vertes")
    val LABEL = mapOf("pleines" to "Heures pleines", "creuses" to "Heures creuses", "vertes" to "Heures vertes")
}

@Serializable data class Plant(val gw: String, val name: String? = null)
@Serializable data class AristonStatus(val configured: Boolean = false, @SerialName("last_test_ok") val lastTestOk: Boolean? = null,
                                       val message: String? = null, val plants: List<Plant> = emptyList(),
                                       val installation: Installation? = null)
@Serializable data class Device(val id: String, val name: String, @SerialName("created_at") val createdAt: Double = 0.0,
                                @SerialName("last_seen") val lastSeen: Double? = null, val revoked: Boolean = false,
                                val current: Boolean = false)
@Serializable data class DevicesResp(val devices: List<Device> = emptyList())
@Serializable data class UsersResp(val users: List<UserDto> = emptyList())
@Serializable data class Alert(val id: Long, val at: Double, val kind: String, val level: String, val message: String)
@Serializable data class AlertsResp(val alerts: List<Alert> = emptyList())

/** Réponse de POST /energy/refresh (serveur 1.2.2). */
@Serializable data class EnergyRefreshResp(val stored: Int = 0, @SerialName("fetched_at") val fetchedAt: Double? = null)
