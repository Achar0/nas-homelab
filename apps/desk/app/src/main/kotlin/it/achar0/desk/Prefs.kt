package it.achar0.desk

import android.content.Context

/** Home's address and the token, typed once in Settings. Private to the app, never in the APK. */
class Prefs(ctx: Context) {
  private val sp = ctx.getSharedPreferences("desk", Context.MODE_PRIVATE)
  var url: String
    get() = sp.getString("url", "") ?: ""
    set(v) = sp.edit().putString("url", v.trim()).apply()
  var token: String
    get() = sp.getString("token", "") ?: ""
    set(v) = sp.edit().putString("token", v.trim()).apply()
  val configured: Boolean get() = url.isNotEmpty() && token.isNotEmpty()
}
