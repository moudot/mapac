package fr.mapac.app

import fr.mapac.app.ui.Fmt
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class FormatTest {
    @Test fun hhmm() {
        assertEquals(450, Fmt.parseHhmm("7:30"))
        assertEquals(450, Fmt.parseHhmm("07h30"))
        assertEquals(1320, Fmt.parseHhmm("2200"))
        assertEquals(0, Fmt.parseHhmm("24:00"))
        assertEquals(360, Fmt.parseHhmm("6"))
        assertNull(Fmt.parseHhmm("25:00")); assertNull(Fmt.parseHhmm("7:75")); assertNull(Fmt.parseHhmm("abc"))
        assertEquals("07:30", Fmt.hhmm(450))
    }

    @Test fun frenchNumbers() {
        assertEquals("1,6", Fmt.num(1.6))
        assertEquals(0.1846, Fmt.parseNum("0,1846")!!, 1e-9)
        assertEquals(12.5, Fmt.parseNum(" 12.5 € ")!!, 1e-9)
        assertEquals("2,35 €", Fmt.eur(2.345))
        assertEquals("tous les jours", Fmt.days(listOf(7, 1, 2, 3, 4, 5, 6)))
        assertEquals("samedi, dimanche".let { "week-end" }, Fmt.days(listOf(6, 7)))
    }

    @Test fun hourSlotsAddDuplicateHour() {
        val s = Fmt.hourSlots(listOf("00:00" to 0.5, "02:00" to 0.2, "02:00" to 0.3, "23:00" to 1.0))
        assertEquals(24, s.size)
        assertEquals(0.5, s[2]!!, 1e-9)
        assertNull(s[1])
        assertEquals(1.0, s[23]!!, 1e-9)
    }
}
