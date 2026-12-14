package fr.mapac.app

import fr.mapac.app.net.ServerUrl
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class ServerUrlTest {
    @Test fun domainBecomesHttps() {
        assertEquals("https://pac.exemple.fr/", ServerUrl.normalize("  pac.exemple.fr "))
        assertEquals("https://pac.exemple.fr/", ServerUrl.normalize("https://pac.exemple.fr/"))
        assertEquals("https://pac.exemple.fr:8443/mapac/", ServerUrl.normalize("HTTPS://pac.exemple.fr:8443/mapac"))
    }

    @Test fun clearTextAndJunkAreRefused() {
        for (bad in listOf("http://pac.exemple.fr", "ftp://x.fr", "", "pac", "https://", "a b.fr", "user@pac.fr")) {
            assertThrows(bad, ServerUrl.Invalid::class.java) { ServerUrl.normalize(bad) }
        }
    }
}
