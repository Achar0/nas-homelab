package it.achar0.desk

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class BatteryTest {
  private val min = 60_000L

  @Test fun first_reading_is_reported() = assertTrue(shouldReport(null, Battery(50, false), 0, 0))

  @Test fun plug_change_is_reported() = assertTrue(shouldReport(Battery(50, false), Battery(50, true), 0, min))

  @Test fun crossing_a_threshold_is_reported() {
    assertTrue(shouldReport(Battery(26, false), Battery(25, false), 0, min))
    assertTrue(shouldReport(Battery(79, true), Battery(80, true), 0, min))
  }

  @Test fun small_changes_wait_for_fifteen_minutes() {
    assertFalse(shouldReport(Battery(50, false), Battery(49, false), 0, 14 * min))
    assertTrue(shouldReport(Battery(50, false), Battery(49, false), 0, 15 * min))
  }
}
