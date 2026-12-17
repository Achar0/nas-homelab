package it.achar0.desk

import android.Manifest
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.PointerInputScope
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.dp
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.lifecycleScope
import java.time.ZoneId
import java.time.ZonedDateTime
import kotlin.random.Random
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

private const val POLL_MS = 60_000L
private const val DRIFT_DP = 6f      // burn-in care: the whole layout moves a little once a minute
private const val HOLD_MS = 2_000L   // Settings: two fingers held this long (one finger opened them by accident)

/** Calls `onHold` when two fingers stay down for HOLD_MS; lifting either one first cancels. */
private suspend fun PointerInputScope.twoFingerHold(onHold: () -> Unit) = awaitEachGesture {
  awaitFirstDown(requireUnconsumed = false)
  // Wait for the second finger; the gesture ends here if the first one lifts alone.
  var down = 1
  while (down == 1) down = awaitPointerEvent().changes.count { it.pressed }
  if (down < 2) return@awaitEachGesture
  // AwaitPointerEventScope.withTimeoutOrNull: null means two fingers were still down at HOLD_MS.
  val lifted = withTimeoutOrNull(HOLD_MS) {
    while (awaitPointerEvent().changes.count { it.pressed } >= 2) Unit
  }
  if (lifted == null) onHold()
}

class MainActivity : ComponentActivity() {
  private lateinit var prefs: Prefs
  private lateinit var calendar: CalendarSource

  private var now by mutableStateOf(ZonedDateTime.now())
  private var plan by mutableStateOf<Plan?>(null)
  private var desk by mutableStateOf<Desk?>(null)
  private var failures by mutableStateOf(0)
  private var badToken by mutableStateOf(false)
  private var battery by mutableStateOf<Battery?>(null)
  private var drift by mutableStateOf(0f to 0f)
  private var settings by mutableStateOf(false)

  private var reported: Battery? = null
  private var reportedAt = 0L

  private val batteryReceiver = object : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) { intent.toBattery()?.let(::onBattery) }
  }

  override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(savedInstanceState)
    prefs = Prefs(this)
    calendar = CalendarSource(this)
    settings = !prefs.configured
    fullscreen()
    if (checkSelfPermission(Manifest.permission.READ_CALENDAR) != PackageManager.PERMISSION_GRANTED) {
      requestPermissions(arrayOf(Manifest.permission.READ_CALENDAR), 1)
    }
    registerReceiver(batteryReceiver, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
    Wake.nextMorning(this)

    lifecycleScope.launch { minuteLoop() }
    lifecycleScope.launch { pollLoop() }

    setContent {
      // Back closes Settings; on the display it does nothing, so a stray swipe can't leave it
      BackHandler { if (settings) settings = false }
      if (settings) {
        SettingsScreen(prefs) { settings = false; lifecycleScope.launch { poll() } }
      } else {
        DeskScreen(
          DeskState(now, plan, desk, nasLine(desk, failures, badToken), battery, drift.first.dp, drift.second.dp),
          Modifier.pointerInput(Unit) { twoFingerHold { settings = true } },
        )
      }
    }
  }

  override fun onResume() {
    super.onResume()
    // The 06:00 alarm resumes this same instance (singleTask), so re-arm tomorrow's here. Not in the
    // minute tick: at 06:00:00 it could replace today's alarm before it fires.
    Wake.nextMorning(this)
    fullscreen()
    tick()
  }

  override fun onDestroy() {
    unregisterReceiver(batteryReceiver)
    super.onDestroy()
  }

  private fun fullscreen() {
    WindowCompat.setDecorFitsSystemWindows(window, false)
    WindowInsetsControllerCompat(window, window.decorView).run {
      hide(WindowInsetsCompat.Type.systemBars())
      systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
    }
  }

  /** Once a minute: clock, plan, drift, and whether the screen may sleep. */
  private fun tick() {
    now = ZonedDateTime.now()
    val ms = now.toInstant().toEpochMilli()
    val day = 24 * 3600_000L
    lifecycleScope.launch {   // the calendar provider is a disk query: keep it off the main thread
      val blocks = withContext(Dispatchers.IO) { calendar.blocks(ms - day, ms + 2 * day) }
      plan = blocks?.let { plan(it, ms, ZoneId.systemDefault()) }
    }
    drift = Random.nextFloat() * 2 * DRIFT_DP - DRIFT_DP to Random.nextFloat() * 2 * DRIFT_DP - DRIFT_DP
    if (isAwake(now.toLocalTime())) {
      window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
    } else {
      window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)   // the normal timeout turns it off
    }
  }

  private suspend fun minuteLoop() {
    while (true) {
      tick()
      delay(60_000L - System.currentTimeMillis() % 60_000L)   // on the minute, so the clock never lags
    }
  }

  private suspend fun pollLoop() {
    while (true) {
      if (prefs.configured && isAwake(ZonedDateTime.now().toLocalTime())) poll()
      delay(POLL_MS)
    }
  }

  private suspend fun poll() {
    when (val r = withContext(Dispatchers.IO) { DeskApi(prefs).get() }) {
      is Fetch.Ok -> { desk = r.desk; failures = 0; badToken = false }
      Fetch.BadToken -> badToken = true
      is Fetch.Failed, Fetch.Unreachable -> { failures += 1; badToken = false }
    }
  }

  private fun onBattery(b: Battery) {
    battery = b
    val t = System.currentTimeMillis()
    if (!prefs.configured || !shouldReport(reported, b, reportedAt, t)) return
    reported = b
    reportedAt = t
    lifecycleScope.launch(Dispatchers.IO) {
      if (!DeskApi(prefs).postBattery(b.level, b.charging)) reportedAt = 0L   // retry on the next change
    }
  }
}
