package fr.mapac.app.crash

import android.content.Context
import android.os.Build
import java.io.File
import java.time.Instant

/**
 * Enregistre le dernier plantage dans un fichier privé de l'appli (jamais envoyé nulle part) pour l'afficher au relancement.
 * La trace est nettoyée : aucun jeton, secret, mot de passe ni adresse de serveur.
 */
object CrashReporter {
    private const val FILE = "last_crash.txt"
    private const val MAX = 7000

    /** Contexte courant (écran, version du serveur…) ajouté à la trace ; ne jamais y mettre de secret. */
    @Volatile var context: String = ""

    fun install(app: Context, version: String) {
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { t, e ->
            runCatching { write(app, report(version, t.name, e)) }
            previous?.uncaughtException(t, e)
        }
    }

    fun report(version: String, thread: String, e: Throwable, now: Instant = Instant.now()): String = sanitize(buildString {
        appendLine("Ma PAC $version – plantage du $now")
        appendLine("Android ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT}) · ${Build.MANUFACTURER} ${Build.MODEL}")
        if (context.isNotBlank()) appendLine(context)
        appendLine("Fil : $thread")
        appendLine()
        append(e.stackTraceToString())
    })

    /** Retire tout ce qui ressemble à un secret et borne la taille. */
    fun sanitize(text: String): String {
        var s = text
        s = Regex("""(?i)(bearer\s+)\S+""").replace(s, "$1***")
        s = Regex("""(?i)("?(?:token|device_secret|device_id|password|old_password|new_password|secret|pwd|authorization|x-device-secret)"?\s*[:=]\s*)("[^"]*"|\S+)""")
            .replace(s) { it.groupValues[1] + "***" }
        s = Regex("""https?://[^\s"')\]]+""").replace(s, "https://<serveur>")
        s = Regex("""(?<![\w.$])[A-Za-z0-9_\-]{28,}(?![\w.$])""").replace(s, "<masqué>")
        s = s.lines().joinToString("\n") { if (it.length > 400) it.take(400) + "…" else it }
        return if (s.length > MAX) s.take(MAX) + "\n… (tronquée)" else s
    }

    private fun file(c: Context) = File(c.filesDir, FILE)
    fun write(c: Context, text: String) { file(c).writeText(text) }
    fun read(c: Context): String? = runCatching { file(c).takeIf { it.exists() }?.readText()?.takeIf { it.isNotBlank() } }.getOrNull()
    fun clear(c: Context) { runCatching { file(c).delete() } }
}
