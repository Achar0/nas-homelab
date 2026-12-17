package it.achar0.desk

import android.content.Intent
import android.os.BatteryManager

data class Battery(val level: Int, val charging: Boolean)

/** "Charging" = on the charger. The charge status can pause (heat, an 80 % hold) while still plugged in,
 *  and that must not count as unplugging: Home would re-arm and push "Stacca" again. */
fun batteryOf(level: Int, scale: Int, plugged: Int): Battery? =
  if (level < 0 || scale <= 0) null   // the broadcast had no level: no reading, rather than "-1 %"
  else Battery(level * 100 / scale, plugged != 0)

fun Intent.toBattery(): Battery? = batteryOf(
  getIntExtra(BatteryManager.EXTRA_LEVEL, -1),
  getIntExtra(BatteryManager.EXTRA_SCALE, 100),
  getIntExtra(BatteryManager.EXTRA_PLUGGED, 0),
)

const val REPORT_EVERY_MS = 15 * 60_000L

/** Report to Home when the plug state changes, when the banner state changes, or every 15 minutes. */
fun shouldReport(prev: Battery?, now: Battery, lastReportMs: Long, nowMs: Long): Boolean =
  prev == null || prev.charging != now.charging ||
    (banner(prev.level, prev.charging) == null) != (banner(now.level, now.charging) == null) ||
    nowMs - lastReportMs >= REPORT_EVERY_MS
