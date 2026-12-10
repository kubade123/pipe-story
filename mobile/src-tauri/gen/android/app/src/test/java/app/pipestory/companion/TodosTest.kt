package app.pipestory.companion

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** 0.24 to-dos on the phone: a tick shows at once, the PC wins when it changed the item later. */
class TodosTest {
  private fun item(id: String, status: String, ms: Long, suggested: Boolean = false) =
    JSONObject().put("id", id).put("text", id).put("status", status).put("updated_ms", ms)
      .put("suggested", if (suggested) JSONObject().put("kind", "activity").put("detail", "x") else JSONObject.NULL)

  private fun ev(id: String, status: String, ms: Long) = JSONObject().put("id", id).put("status", status).put("updated_ms", ms)

  @Test fun ids() {
    assertTrue(Todos.validId("td-1f3a9c0b2e"))
    assertTrue(Todos.validId("td-m1f3a9c0b2"))
    assertFalse(Todos.validId("../x"))
    assertFalse(Todos.validId("td-"))
    assertFalse(Todos.validId("td-ABC"))
  }

  @Test fun tickAppliesWhenNewer() {
    val m = Todos.merge(JSONArray().put(item("td-a1", "open", 100)), listOf(ev("td-a1", "done", 200)))
    assertEquals("done", m.getJSONObject(0).getString("status"))
    assertEquals("you", m.getJSONObject(0).getString("done_by"))
  }

  @Test fun pcWinsWhenItChangedLater() {
    val m = Todos.merge(JSONArray().put(item("td-a1", "open", 300)), listOf(ev("td-a1", "done", 200)))
    assertEquals("open", m.getJSONObject(0).getString("status"))
  }

  @Test fun confirmingASuggestionIsDoneBySuggested() {
    val m = Todos.merge(JSONArray().put(item("td-a1", "open", 100, suggested = true)), listOf(ev("td-a1", "done", 200)))
    assertEquals("suggested", m.getJSONObject(0).getString("done_by"))
    assertTrue(m.getJSONObject(0).isNull("suggested"))
  }

  @Test fun untouchedItemsAndUnknownEventsStay() {
    val m = Todos.merge(JSONArray().put(item("td-a1", "open", 1)).put(item("td-b2", "done", 1)), listOf(ev("td-zz", "done", 9)))
    assertEquals(2, m.length())
    assertEquals("open", m.getJSONObject(0).getString("status"))
  }
}
