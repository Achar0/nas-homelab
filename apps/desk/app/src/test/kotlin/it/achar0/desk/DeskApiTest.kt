package it.achar0.desk

import org.junit.Assert.assertEquals
import org.junit.Test

class DeskApiTest {
  @Test fun parse_with_weather() {
    val json = """{"status":{"ok":false,"items":[{"title":"Storage needs a look","level":"normal"}]},
      "weather":{"now":{"temp":7,"icon":"☁️"},"tip":{"it":"Porta l'ombrello"}},"now":1}"""
    assertEquals(Desk(false, listOf("Storage needs a look"), 7, "☁️", "Porta l'ombrello"), parseDesk(json))
  }

  @Test fun parse_without_weather() {
    val json = """{"status":{"ok":true,"items":[]},"weather":null,"now":1}"""
    assertEquals(Desk(true, emptyList(), null, null, null), parseDesk(json))
  }
}
