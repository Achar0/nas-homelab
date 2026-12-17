package it.achar0.desk

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import java.time.ZonedDateTime

/**
 * Bringing the activity to the front from the background is blocked on Android 14+, except through
 * an alarm clock whose PendingIntent is the activity itself. Used for 06:00 and right after boot.
 */
object Wake {
  private fun activity(ctx: Context, code: Int) = PendingIntent.getActivity(
    ctx, code, Intent(ctx, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
    PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
  )

  fun at(ctx: Context, epochMs: Long, code: Int = 6) {
    val am = ctx.getSystemService(AlarmManager::class.java)
    val pi = activity(ctx, code)
    am.setAlarmClock(AlarmManager.AlarmClockInfo(epochMs, pi), pi)
  }

  fun nextMorning(ctx: Context) = at(ctx, nextWake(ZonedDateTime.now()).toInstant().toEpochMilli())
}

class BootReceiver : BroadcastReceiver() {
  override fun onReceive(ctx: Context, intent: Intent) {
    Wake.at(ctx, System.currentTimeMillis() + 5_000, code = 1)   // open the display a few seconds after boot
    Wake.nextMorning(ctx)
  }
}
