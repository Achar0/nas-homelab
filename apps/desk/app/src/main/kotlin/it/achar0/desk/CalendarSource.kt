package it.achar0.desk

import android.Manifest
import android.content.ContentUris
import android.content.Context
import android.content.pm.PackageManager
import android.provider.CalendarContract.Instances

/** Calendar instances from the phone's own calendars (the synced Google account). Null without permission. */
class CalendarSource(private val ctx: Context) {
  fun blocks(from: Long, to: Long): List<Block>? {
    if (ctx.checkSelfPermission(Manifest.permission.READ_CALENDAR) != PackageManager.PERMISSION_GRANTED) return null
    val uri = Instances.CONTENT_URI.buildUpon().also {
      ContentUris.appendId(it, from)
      ContentUris.appendId(it, to)
    }.build()
    val cols = arrayOf(Instances.TITLE, Instances.BEGIN, Instances.END, Instances.DISPLAY_COLOR, Instances.ALL_DAY)
    val out = mutableListOf<Block>()
    ctx.contentResolver.query(uri, cols, "${Instances.VISIBLE} = 1", null, "${Instances.BEGIN} ASC")?.use { c ->
      while (c.moveToNext()) {
        val allDay = c.getInt(4) == 1
        // all-day instances are stored in UTC midnights: move them to local midnights
        val (start, end) = if (allDay) utcDayToLocal(c.getLong(1)) to utcDayToLocal(c.getLong(2)) else c.getLong(1) to c.getLong(2)
        out += Block(c.getString(0) ?: "", start, end, c.getInt(3), allDay)
      }
    }
    return out
  }

  private fun utcDayToLocal(ms: Long): Long {
    val day = java.time.Instant.ofEpochMilli(ms).atZone(java.time.ZoneOffset.UTC).toLocalDate()
    return day.atStartOfDay(java.time.ZoneId.systemDefault()).toInstant().toEpochMilli()
  }
}
