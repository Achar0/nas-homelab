package it.achar0.desk

import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneId
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PlanningTest {
  private val zone = ZoneId.of("Europe/Rome")

  private fun ms(day: Int, h: Int, m: Int = 0) =
    LocalDateTime.of(2026, 12, day, h, m).atZone(zone).toInstant().toEpochMilli()

  private fun block(title: String, day: Int, h0: Int, m0: Int, h1: Int, m1: Int) =
    Block(title, ms(day, h0, m0), ms(day, h1, m1), 0, false)

  private fun allDay(title: String, from: Int, toExclusive: Int) =
    Block(title, LocalDate.of(2026, 12, from).atStartOfDay(zone).toInstant().toEpochMilli(),
      LocalDate.of(2026, 12, toExclusive).atStartOfDay(zone).toInstant().toEpochMilli(), 0, true)

  private val friday = listOf(
    block("Systems", 18, 8, 15, 11, 15),
    block("Circuits", 18, 12, 0, 14, 0),
    block("Lab theory", 18, 14, 15, 16, 15),
    block("Lab review", 18, 16, 30, 18, 0),
  )

  @Test fun current_and_next() {
    val p = plan(friday, ms(18, 14, 32), zone)
    assertEquals("Lab theory", p.current?.title)
    assertEquals(listOf("Lab review"), p.next.map { it.title })
    assertFalse(p.tomorrow)
  }

  @Test fun next_is_at_most_three() {
    val p = plan(friday, ms(18, 7, 0), zone)
    assertNull(p.current)
    assertEquals(listOf("Systems", "Circuits", "Lab theory"), p.next.map { it.title })
  }

  @Test fun two_next_while_a_block_is_running() {
    val p = plan(friday, ms(18, 8, 30), zone)
    assertEquals("Systems", p.current?.title)
    assertEquals(listOf("Circuits", "Lab theory"), p.next.map { it.title })
  }

  @Test fun overlap_latest_start_wins() {
    val p = plan(listOf(block("Long", 18, 14, 0, 16, 0), block("Short", 18, 14, 15, 15, 0)), ms(18, 14, 30), zone)
    assertEquals("Short", p.current?.title)
  }

  @Test fun between_blocks() {
    val p = plan(friday, ms(18, 11, 30), zone)
    assertNull(p.current)
    assertEquals("Circuits", p.next.first().title)
  }

  @Test fun after_last_goes_tomorrow() {
    val blocks = friday + listOf(block("Systems 2", 19, 8, 20, 11, 20), block("Circuits redo", 19, 12, 45, 14, 15))
    val p = plan(blocks, ms(18, 18, 30), zone)
    assertNull(p.current)
    assertTrue(p.tomorrow)
    assertEquals(listOf("Systems 2", "Circuits redo"), p.next.map { it.title })
  }

  @Test fun all_day_never_current() {
    val p = plan(listOf(allDay("Festa", 18, 19), allDay("Sessione", 17, 21), block("Systems", 18, 8, 15, 11, 15)), ms(18, 9, 0), zone)
    assertEquals("Systems", p.current?.title)
    assertEquals(listOf("Festa", "Sessione"), p.allDay.map { it.title })
    assertTrue(p.next.isEmpty())
  }

  @Test fun all_day_tomorrow_is_not_today() {
    val p = plan(listOf(allDay("Domani", 19, 20)), ms(18, 9, 0), zone)
    assertTrue(p.allDay.isEmpty())
  }

  @Test fun empty() {
    assertEquals(Plan(emptyList(), null, emptyList(), true), plan(emptyList(), ms(18, 9, 0), zone))
  }

  @Test fun multi_day_timed_event_sits_with_all_day() {
    // a trip from yesterday 10:00 to tomorrow 18:00 must not stay "ORA" all day
    val trip = Block("Trip", ms(17, 10), ms(19, 18), 0, false)
    val p = plan(listOf(trip, block("Systems", 18, 14, 0, 16, 0)), ms(18, 9, 0), zone)
    assertEquals(null, p.current)
    assertEquals(listOf("Trip"), p.allDay.map { it.title })
    assertEquals(listOf("Systems"), p.next.map { it.title })
  }
}
