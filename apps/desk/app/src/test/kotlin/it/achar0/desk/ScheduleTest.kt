package it.achar0.desk

import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ScheduleTest {
  private val zone = ZoneId.of("Europe/Rome")

  @Test fun awake_window() {
    assertFalse(isAwake(LocalTime.of(5, 59)))
    assertTrue(isAwake(LocalTime.of(6, 0)))
    assertTrue(isAwake(LocalTime.of(22, 59)))
    assertFalse(isAwake(LocalTime.of(23, 0)))
  }

  @Test fun next_wake_after_bedtime_is_tomorrow() {
    val now = ZonedDateTime.of(2026, 12, 18, 23, 30, 0, 0, zone)
    assertEquals(ZonedDateTime.of(2026, 12, 19, 6, 0, 0, 0, zone), nextWake(now))
  }

  @Test fun next_wake_before_six_is_today() {
    val now = ZonedDateTime.of(2026, 12, 18, 5, 0, 0, 0, zone)
    assertEquals(ZonedDateTime.of(2026, 12, 18, 6, 0, 0, 0, zone), nextWake(now))
  }

  @Test fun next_wake_at_six_exactly_is_tomorrow() {
    val now = ZonedDateTime.of(2026, 12, 18, 6, 0, 0, 0, zone)
    assertEquals(ZonedDateTime.of(2026, 12, 19, 6, 0, 0, 0, zone), nextWake(now))
  }
}
