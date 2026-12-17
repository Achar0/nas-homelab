package it.achar0.desk

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.time.Instant
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.time.format.TextStyle
import java.util.Locale

private val PRIMARY = Color(0xFFEDEDED)
private val SECONDARY = Color(0xFF8E8E93)
private val FAINT = Color(0xFF3A3A3C)
private val AMBER = Color(0xFFFFB340)
private val RED = Color(0xFFFF6961)
private val GREEN = Color(0xFF30D158)
private val IT = Locale.ITALIAN
private val HM: DateTimeFormatter = DateTimeFormatter.ofPattern("HH:mm")

/** Everything the screen shows, gathered by MainActivity. */
data class DeskState(
  val now: ZonedDateTime,
  val plan: Plan?,             // null: no calendar permission
  val desk: Desk?,
  val nas: Pair<String, Boolean>,
  val battery: Battery?,
  val driftX: Dp,
  val driftY: Dp,
)

@Composable
fun DeskScreen(s: DeskState, modifier: Modifier = Modifier) {
  Box(modifier.fillMaxSize().background(Color.Black)) {
    Row(
      Modifier.fillMaxSize().offset(s.driftX, s.driftY).padding(horizontal = 40.dp, vertical = 24.dp),
      horizontalArrangement = Arrangement.spacedBy(40.dp),
    ) {
      Column(Modifier.weight(1.6f).fillMaxHeight()) {
        Text(dateLine(s.now), color = SECONDARY, fontSize = 22.sp)
        s.battery?.let { b -> banner(b.level, b.charging) }?.let {
          Spacer(Modifier.height(10.dp))
          Text(it, color = AMBER, fontSize = 20.sp, fontWeight = FontWeight.Medium)
        }
        Spacer(Modifier.height(22.dp))
        PlanColumn(s.plan, s.now)
      }
      Column(Modifier.weight(1f).fillMaxHeight(), horizontalAlignment = Alignment.End) {
        BatteryLine(s.battery)
        Spacer(Modifier.weight(1f))
        Text(s.now.format(HM), color = PRIMARY, fontSize = 88.sp, fontWeight = FontWeight.Light, maxLines = 1)
        Spacer(Modifier.height(8.dp))
        WeatherBlock(s.desk)
        Spacer(Modifier.weight(1f))
        Text(
          s.nas.first, color = if (s.nas.second) AMBER else SECONDARY, fontSize = 20.sp,
          maxLines = 2, overflow = TextOverflow.Ellipsis, textAlign = TextAlign.End,
        )
      }
    }
  }
}

private fun dateLine(now: ZonedDateTime): String {
  val day = now.dayOfWeek.getDisplayName(TextStyle.FULL, IT).replaceFirstChar { it.uppercase() }
  return "$day ${now.dayOfMonth} ${now.month.getDisplayName(TextStyle.FULL, IT)}"
}

private fun hm(ms: Long, zone: ZoneId) = Instant.ofEpochMilli(ms).atZone(zone).format(HM)

@Composable
private fun PlanColumn(plan: Plan?, now: ZonedDateTime) {
  if (plan == null) return Line("Permesso calendario mancante", AMBER, 22.sp)
  plan.allDay.firstOrNull()?.let {
    Line(plan.allDay.joinToString(" · ") { b -> b.title }, SECONDARY, 18.sp)
    Spacer(Modifier.height(14.dp))
  }
  val cur = plan.current
  if (cur != null) {
    Row(verticalAlignment = Alignment.Top) {
      Dot(cur.color, 14.dp, Modifier.padding(top = 12.dp))
      Spacer(Modifier.width(14.dp))
      Text("ORA", color = SECONDARY, fontSize = 18.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 8.dp))
      Spacer(Modifier.width(12.dp))
      Line(cur.title, PRIMARY, 30.sp, FontWeight.Medium)
    }
    Spacer(Modifier.height(12.dp))
    Progress(cur, now.toInstant().toEpochMilli())
    Spacer(Modifier.height(6.dp))
    Text("fino alle ${hm(cur.end, now.zone)}", color = SECONDARY, fontSize = 18.sp, modifier = Modifier.padding(start = 28.dp))
    Spacer(Modifier.height(24.dp))
  }
  if (plan.tomorrow && plan.next.isNotEmpty()) {
    Text("DOMANI", color = SECONDARY, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
    Spacer(Modifier.height(10.dp))
  }
  if (cur == null && plan.next.isEmpty()) {
    Line("Niente in programma", SECONDARY, 26.sp)
  }
  plan.next.forEach { b ->
    Row(verticalAlignment = Alignment.Top, modifier = Modifier.padding(bottom = 14.dp)) {
      Dot(b.color, 10.dp, Modifier.padding(top = 10.dp))
      Spacer(Modifier.width(16.dp))
      Text(hm(b.start, now.zone), color = SECONDARY, fontSize = 22.sp)
      Spacer(Modifier.width(14.dp))
      Line(b.title, PRIMARY, 22.sp)
    }
  }
}

@Composable
private fun Line(
  text: String, color: Color, size: TextUnit, weight: FontWeight = FontWeight.Normal, align: TextAlign? = null,
) = Text(text, color = color, fontSize = size, fontWeight = weight, maxLines = 2, overflow = TextOverflow.Ellipsis, textAlign = align)

@Composable
private fun Dot(color: Int, size: Dp, modifier: Modifier = Modifier) =
  Box(modifier.size(size).clip(CircleShape).background(if (color == 0) SECONDARY else Color(color)))

@Composable
private fun Progress(b: Block, now: Long) {
  val f = ((now - b.start).toFloat() / (b.end - b.start).coerceAtLeast(1)).coerceIn(0f, 1f)
  Box(Modifier.padding(start = 28.dp).fillMaxWidth().height(6.dp).clip(RoundedCornerShape(3.dp)).background(FAINT)) {
    Box(Modifier.fillMaxWidth(f).height(6.dp).clip(RoundedCornerShape(3.dp)).background(if (b.color == 0) PRIMARY else Color(b.color)))
  }
}

@Composable
private fun BatteryLine(b: Battery?) {
  if (b == null) return
  val color = when {
    b.level <= LOW && !b.charging -> RED
    b.charging -> GREEN
    else -> SECONDARY
  }
  Text((if (b.charging) "⚡ " else "") + "${b.level}%", color = color, fontSize = 20.sp)
}

@Composable
private fun WeatherBlock(d: Desk?) {
  if (d?.temp == null) return
  Text("${d.icon ?: ""} ${d.temp}°", color = PRIMARY, fontSize = 34.sp)
  d.tip?.let { Line(it, SECONDARY, 20.sp, align = TextAlign.End) }
}
