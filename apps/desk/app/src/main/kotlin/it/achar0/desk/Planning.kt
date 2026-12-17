package it.achar0.desk

import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId

/** One calendar instance. Times are epoch ms; all-day events run from local midnight to midnight (end exclusive). */
data class Block(val title: String, val start: Long, val end: Long, val color: Int, val allDay: Boolean)

/** What the left column shows. `tomorrow` = today has nothing left, so `next` lists tomorrow's first blocks. */
data class Plan(val allDay: List<Block>, val current: Block?, val next: List<Block>, val tomorrow: Boolean)

private const val NEXT_MAX = 3
private const val NEXT_WITH_CURRENT = 2   // two-line titles: the current block plus 2 fill the screen
private const val DAY_MS = 24 * 3600_000L

fun plan(blocks: List<Block>, now: Long, zone: ZoneId): Plan {
  val today = Instant.ofEpochMilli(now).atZone(zone).toLocalDate()
  fun startOf(d: LocalDate) = d.atStartOfDay(zone).toInstant().toEpochMilli()
  val todayStart = startOf(today)
  val tomorrowStart = startOf(today.plusDays(1))
  val dayAfter = startOf(today.plusDays(2))

  // timed events of a day or more (a trip, a conference) read like all-day ones, not as "ORA" for days
  val (long, short) = blocks.partition { it.allDay || it.end - it.start >= DAY_MS }
  val allDay = long.filter { it.start < tomorrowStart && it.end > todayStart }
  val timed = short.sortedBy { it.start }
  // overlapping blocks: the one that started last is what you are doing now
  val current = timed.filter { it.start <= now && now < it.end }.maxByOrNull { it.start }
  val laterToday = timed.filter { it.start > now && it.start < tomorrowStart }
  if (current != null || laterToday.isNotEmpty()) {
    return Plan(allDay, current, laterToday.take(if (current != null) NEXT_WITH_CURRENT else NEXT_MAX), false)
  }
  val tomorrow = timed.filter { it.start >= tomorrowStart && it.start < dayAfter }
  return Plan(allDay, null, tomorrow.take(NEXT_MAX), true)
}
