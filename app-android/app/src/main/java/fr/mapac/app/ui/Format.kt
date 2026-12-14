package fr.mapac.app.ui

import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

object Fmt {
    private val FR = Locale.FRANCE
    val DAYS = listOf("L", "M", "M", "J", "V", "S", "D")
    val DAY_SHORT = listOf("Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim")
    val DAY_NAMES = listOf("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
    val MONTHS = listOf("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc.")

    fun hhmm(min: Int): String = "%02d:%02d".format(FR, (min / 60) % 24, min % 60)

    /** "7:30", "07:30", "0730" ou "24:00" -> minutes ; null si invalide. */
    fun parseHhmm(s: String): Int? {
        val t = s.trim().replace('h', ':').replace('H', ':')
        val (h, m) = when {
            t.contains(':') -> t.substringBefore(':') to t.substringAfter(':').ifEmpty { "0" }
            t.length in 3..4 -> t.dropLast(2) to t.takeLast(2)
            t.length in 1..2 -> t to "0"
            else -> return null
        }
        val hi = h.toIntOrNull() ?: return null
        val mi = m.toIntOrNull() ?: return null
        if (hi !in 0..24 || mi !in 0..59 || (hi == 24 && mi != 0)) return null
        return (hi * 60 + mi) % 1440
    }

    fun num(v: Double?, decimals: Int = 1): String = if (v == null) "–" else "%.${decimals}f".format(FR, v)
    fun temp(v: Double?) = if (v == null) "–" else num(v) + " °C"
    fun kwh(v: Double?) = if (v == null) "–" else num(v, if (v < 10) 2 else 1) + " kWh"
    fun eur(v: Double?) = if (v == null) "–" else "%.2f €".format(FR, v)
    fun parseNum(s: String): Double? = s.trim().replace(',', '.').replace("€", "").trim().toDoubleOrNull()

    fun dateTime(epoch: Double?, zone: ZoneId = ZoneId.systemDefault()): String =
        if (epoch == null) "–" else DateTimeFormatter.ofPattern("EEE d MMM HH:mm", FR).format(Instant.ofEpochMilli((epoch * 1000).toLong()).atZone(zone))

    /** Heure locale « 20 h 15 ». */
    fun hourLabel(epoch: Double?, zone: ZoneId = ZoneId.systemDefault()): String =
        if (epoch == null) "aucun" else DateTimeFormatter.ofPattern("H 'h' mm", FR).format(Instant.ofEpochMilli((epoch * 1000).toLong()).atZone(zone))

    fun days(days: List<Int>): String = when (days.sorted()) {
        listOf(1, 2, 3, 4, 5, 6, 7) -> "tous les jours"
        listOf(1, 2, 3, 4, 5) -> "lundi au vendredi"
        listOf(6, 7) -> "week-end"
        else -> days.sorted().filter { it in 1..7 }.joinToString(", ") { DAY_NAMES[it - 1] }
    }

    fun role(r: String) = when (r) { "superadmin" -> "Super admin"; "admin" -> "Admin"; else -> "Utilisateur" }

    /** 24 colonnes horaires (00:00 … 23:00) pour le graphique ; heures absentes = null. */
    fun hourSlots(hours: List<Pair<String, Double>>): List<Double?> {
        val out = MutableList<Double?>(24) { null }
        for ((local, v) in hours) {
            val h = local.substringBefore(':').toIntOrNull() ?: continue
            if (h in 0..23) out[h] = (out[h] ?: 0.0) + v   // jour de 25 h (heure d'hiver) : les deux 02:00 s'additionnent
        }
        return out
    }
}
