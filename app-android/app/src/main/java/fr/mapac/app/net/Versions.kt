package fr.mapac.app.net

/** Version minimale du serveur pour toutes les fonctions de l'appli 1.2.x (offres par catégorie, jours indépendants, eau chaude). */
object Versions {
    const val SERVER_MIN = "1.2.0"

    /** Compare « 1.2.0 » et « 1.10.1 » numériquement ; false si la version est inconnue (on ne bloque pas). */
    fun isOlder(version: String?, than: String = SERVER_MIN): Boolean {
        val a = parse(version) ?: return false
        val b = parse(than) ?: return false
        for (i in 0 until maxOf(a.size, b.size)) {
            val x = a.getOrElse(i) { 0 }; val y = b.getOrElse(i) { 0 }
            if (x != y) return x < y
        }
        return false
    }

    private fun parse(v: String?): List<Int>? =
        v?.trim()?.takeIf { it.isNotEmpty() }?.split('.', '-', '+')?.takeWhile { p -> p.all { it.isDigit() } && p.isNotEmpty() }?.map { it.toInt() }?.takeIf { it.isNotEmpty() }
}
