package it.achar0.desk

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class BannerTest {
  @Test fun battery_banner() {
    assertEquals("Collega il caricatore · 25%", banner(25, false))
    assertNull(banner(26, false))
    assertEquals("Stacca il caricatore · 80%", banner(80, true))
    assertNull(banner(80, false))
    assertNull(banner(25, true))
  }

  private val ok = Desk(true, emptyList(), null, null, null)
  private val two = Desk(false, listOf("Storage needs a look", "Ad blocking is down"), null, null, null)

  @Test fun nas_line_ok_until_three_failures() {
    assertEquals("NAS ✓ tutto ok" to false, nasLine(ok, 2, false))
    assertEquals("NAS non raggiungibile" to true, nasLine(ok, 3, false))
  }

  @Test fun nas_line_bad_token_wins() {
    assertEquals("Token non valido" to true, nasLine(ok, 5, true))
  }

  @Test fun nas_line_problems() {
    assertEquals("Storage needs a look +1" to true, nasLine(two, 0, false))
    assertEquals("Storage needs a look" to true, nasLine(two.copy(problems = two.problems.take(1)), 0, false))
  }

  @Test fun nas_line_before_first_answer() {
    assertEquals("NAS …" to false, nasLine(null, 0, false))
  }
}
