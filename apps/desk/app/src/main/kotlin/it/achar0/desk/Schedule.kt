package it.achar0.desk

import java.time.LocalTime
import java.time.ZonedDateTime

// The owner's day: the screen stays on from 06:00 to 23:00 and may sleep the rest of the night.
val WAKE: LocalTime = LocalTime.of(6, 0)
val SLEEP: LocalTime = LocalTime.of(23, 0)

/** Computed from the wall clock every tick, so a reboot or a clock change needs no stored state. */
fun isAwake(t: LocalTime): Boolean = !t.isBefore(WAKE) && t.isBefore(SLEEP)

/** The next 06:00 strictly after `now`. */
fun nextWake(now: ZonedDateTime): ZonedDateTime {
  val today = now.with(WAKE).withSecond(0).withNano(0)
  return if (now.isBefore(today)) today else today.plusDays(1)
}
