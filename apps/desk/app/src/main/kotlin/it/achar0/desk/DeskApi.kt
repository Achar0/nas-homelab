package it.achar0.desk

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
  /** Home answered something else: 404 = desk off (DESK_TOKEN empty) or a wrong address. */
  data class Failed(val code: Int) : Fetch
  data object Unreachable : Fetch
}

/** HTTP status → what the screen shows. `body` is read only on 200. */
fun fetchOf(code: Int, body: () -> String): Fetch = when (code) {
  200 -> try { Fetch.Ok(parseDesk(body())) } catch (e: org.json.JSONException) { Fetch.Unreachable }
  401 -> Fetch.BadToken
  else -> Fetch.Failed(code)
}

/** Home over HTTPS with the bearer token. Blocking: call it off the main thread.
 *  Never throws: a bad address (not http, malformed) counts as unreachable. */
class DeskApi(private val url: String, private val token: String) {
  constructor(prefs: Prefs) : this(prefs.url, prefs.token)

  fun get(): Fetch = try {
    val c = open("/api/desk", "GET")
    try { fetchOf(c.responseCode) { c.inputStream.bufferedReader().readText() } } finally { c.disconnect() }
  } catch (e: Exception) { Fetch.Unreachable }

  fun postBattery(level: Int, charging: Boolean): Boolean = try {
    val c = open("/api/desk/battery", "POST")
    try {
      c.doOutput = true
      c.setRequestProperty("Content-Type", "application/json")
      c.outputStream.use { it.write("""{"level":$level,"charging":$charging}""".toByteArray()) }
      c.responseCode == 204
    } finally { c.disconnect() }
  } catch (e: Exception) { false }

  private fun open(path: String, method: String): HttpURLConnection {
    val c = URL(url.trimEnd('/') + path).openConnection() as HttpURLConnection
    c.requestMethod = method
    c.connectTimeout = 10_000
    c.readTimeout = 10_000
    c.setRequestProperty("Authorization", "Bearer " + token)
    return c
  }
}
