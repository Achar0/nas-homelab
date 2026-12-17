package it.achar0.desk

import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import org.json.JSONObject

/** What Home's GET /api/desk says, reduced to what the screen shows. */
data class Desk(val ok: Boolean, val problems: List<String>, val temp: Int?, val icon: String?, val tip: String?)

fun parseDesk(json: String): Desk {
  val o = JSONObject(json)
  val status = o.getJSONObject("status")
  val items = status.getJSONArray("items")
  val problems = (0 until items.length()).map { items.getJSONObject(it).getString("title") }
  val w = o.optJSONObject("weather")
  val now = w?.optJSONObject("now")
  return Desk(
    status.getBoolean("ok"), problems,
    now?.takeIf { it.has("temp") }?.getInt("temp"),
    now?.optString("icon")?.ifEmpty { null },
    w?.optJSONObject("tip")?.optString("it")?.ifEmpty { null },
  )
}

sealed interface Fetch {
  data class Ok(val desk: Desk) : Fetch
  data object BadToken : Fetch
  data object Unreachable : Fetch
}

/** Home over HTTPS with the bearer token. Blocking: call it off the main thread. */
class DeskApi(private val prefs: Prefs) {
  fun get(): Fetch = try {
    val c = open("/api/desk", "GET")
    try {
      when (c.responseCode) {
        200 -> Fetch.Ok(parseDesk(c.inputStream.bufferedReader().readText()))
        401 -> Fetch.BadToken
        else -> Fetch.Unreachable
      }
    } finally { c.disconnect() }
  } catch (e: IOException) { Fetch.Unreachable } catch (e: org.json.JSONException) { Fetch.Unreachable }

  fun postBattery(level: Int, charging: Boolean): Boolean = try {
    val c = open("/api/desk/battery", "POST")
    try {
      c.doOutput = true
      c.setRequestProperty("Content-Type", "application/json")
      c.outputStream.use { it.write("""{"level":$level,"charging":$charging}""".toByteArray()) }
      c.responseCode == 204
    } finally { c.disconnect() }
  } catch (e: IOException) { false }

  private fun open(path: String, method: String): HttpURLConnection {
    val c = URL(prefs.url.trimEnd('/') + path).openConnection() as HttpURLConnection
    c.requestMethod = method
    c.connectTimeout = 10_000
    c.readTimeout = 10_000
    c.setRequestProperty("Authorization", "Bearer " + prefs.token)
    return c
  }
}
