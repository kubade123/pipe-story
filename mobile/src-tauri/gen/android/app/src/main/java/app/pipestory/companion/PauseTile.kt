package app.pipestory.companion

import android.graphics.drawable.Icon
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService

/**
 * 0.24 Quick Settings tile "PipeStory": tap to pause or resume this phone's tracking (usage and
 * songs; the same phone pause as in the app, so the PC hears it with the next sync). The tile
 * shows the state: lit = tracking, dim = paused. The owner adds the tile; nothing is added for them.
 */
class PauseTile : TileService() {
  override fun onStartListening() = render()

  override fun onClick() {
    val ctx = applicationContext
    val store = Store(ctx)
    // a pause also lasts through the PC being asleep: Sync.setPause queues it for the PC
    Sync.setPause(store, "phone", !store.paused, null)
    MediaListener.refresh()
    render()
    if (store.paired) Thread { Sync.pauseNow(ctx) }.start()
  }

  private fun render() {
    val tile = qsTile ?: return
    val store = Store(applicationContext)
    val on = !store.paused
    tile.label = "PipeStory"
    tile.state = if (on) Tile.STATE_ACTIVE else Tile.STATE_INACTIVE
    tile.icon = Icon.createWithResource(this, if (on) R.drawable.ic_tile_on else R.drawable.ic_tile_paused)
    if (android.os.Build.VERSION.SDK_INT >= 29) {
      tile.subtitle = if (on) I18n.text(store, "tile_on", "Tracking") else I18n.text(store, "tile_paused", "Paused")
    }
    tile.updateTile()
  }
}
