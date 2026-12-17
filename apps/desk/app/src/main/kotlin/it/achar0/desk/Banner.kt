package it.achar0.desk

// Same thresholds as Home's desk.py, so the screen agrees with the pushes even when the NAS is down.
const val LOW = 25
const val FULL = 80
const val FAILURES_BEFORE_UNREACHABLE = 3

fun banner(level: Int, charging: Boolean): String? = when {
  level <= LOW && !charging -> "Collega il caricatore · $level%"
  level >= FULL && charging -> "Stacca il caricatore · $level%"
  else -> null
}

/** The NAS line: text and whether it is a warning (shown in amber). */
fun nasLine(last: Desk?, failures: Int, badToken: Boolean): Pair<String, Boolean> = when {
  badToken -> "Token non valido" to true
  failures >= FAILURES_BEFORE_UNREACHABLE -> "NAS non raggiungibile" to true
  last == null -> "NAS …" to false
  last.ok || last.problems.isEmpty() -> "NAS ✓ tutto ok" to false
  last.problems.size == 1 -> last.problems[0] to true
  else -> "${last.problems[0]} +${last.problems.size - 1}" to true
}
