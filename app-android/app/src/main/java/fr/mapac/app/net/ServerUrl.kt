package fr.mapac.app.net

/** Normalise l'adresse saisie : HTTPS obligatoire, domaine seul accepté (https:// ajouté). */
object ServerUrl {
    class Invalid(message: String) : Exception(message)

    fun normalize(input: String): String {
        var s = input.trim()
        if (s.isEmpty()) throw Invalid("Saisis le nom de domaine du serveur.")
        if (s.startsWith("http://", ignoreCase = true)) throw Invalid("HTTPS obligatoire : l'adresse doit commencer par https://")
        if (!s.startsWith("https://", ignoreCase = true)) {
            if (s.contains("://")) throw Invalid("HTTPS obligatoire.")
            s = "https://$s"
        }
        val rest = s.substring(8).trimEnd('/')
        val host = rest.substringBefore('/')
        if (host.isEmpty() || host.contains(' ') || host.contains('@')) throw Invalid("Nom de domaine invalide.")
        val name = host.substringBefore(':')
        if (!name.contains('.') && name != "localhost") throw Invalid("Nom de domaine invalide (ex. pac.exemple.fr).")
        val path = rest.substringAfter('/', "")
        return "https://$host/" + if (path.isEmpty()) "" else "$path/"
    }
}
