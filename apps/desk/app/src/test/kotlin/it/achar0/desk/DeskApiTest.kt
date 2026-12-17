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

class FetchTest {
  @Test fun status_codes() {
    assertEquals(Fetch.Ok(Desk(true, emptyList(), null, null, null)),
      fetchOf(200) { """{"status":{"ok":true,"items":[]},"weather":null,"now":1}""" })
    assertEquals(Fetch.BadToken, fetchOf(401) { "" })
    assertEquals(Fetch.Failed(404), fetchOf(404) { "" })
    assertEquals(Fetch.Failed(502), fetchOf(502) { "" })
  }

  @Test fun broken_json_is_unreachable() = assertEquals(Fetch.Unreachable, fetchOf(200) { "<html>" })

  @Test fun a_non_http_address_does_not_crash() {
    assertEquals(Fetch.Unreachable, DeskApi("file:///nope", "t").get())
    assertEquals(Fetch.Unreachable, DeskApi("nonsense", "t").get())
    assertEquals(false, DeskApi("file:///nope", "t").postBattery(50, false))
  }
}
