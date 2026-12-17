package it.achar0.desk

import android.content.Intent
import android.os.BatteryManager

data class Battery(val level: Int, val charging: Boolean)

fun Intent.toBattery(): Battery {
  val level = getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
  val scale = getIntExtra(BatteryManager.EXTRA_SCALE, 100).coerceAtLeast(1)
  val status = getIntExtra(BatteryManager.EXTRA_STATUS, -1)
  val charging = status == BatteryManager.BATTERY_STATUS_CHARGING || status == BatteryManager.BATTERY_STATUS_FULL
  return Battery(level * 100 / scale, charging)
}

const val REPORT_EVERY_MS = 15 * 60_000L

/** Report to Home when the plug state changes, when the banner state changes, or every 15 minutes. */
fun shouldReport(prev: Battery?, now: Battery, lastReportMs: Long, nowMs: Long): Boolean =
  prev == null || prev.charging != now.charging ||
    (banner(prev.level, prev.charging) == null) != (banner(now.level, now.charging) == null) ||
    nowMs - lastReportMs >= REPORT_EVERY_MS
