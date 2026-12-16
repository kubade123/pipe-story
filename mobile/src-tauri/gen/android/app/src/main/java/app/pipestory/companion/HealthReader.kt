package app.pipestory.companion

import android.content.Context
import android.os.Build
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.records.SleepSessionRecord
import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.request.AggregateGroupByDurationRequest
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import kotlinx.coroutines.runBlocking
import java.time.Duration
import java.time.Instant

/**
 * Health Connect, read only: sleep sessions (start and end, no stages) and steps per hour.
 * No other record type is ever read. Blocking calls: never on the main thread.
 */
object HealthReader {
  val SLEEP: String = HealthPermission.getReadPermission(SleepSessionRecord::class)
  val STEPS: String = HealthPermission.getReadPermission(StepsRecord::class)
  /** Lets the 30-minute background sync read too; without it only an open app reads. */
  const val BACKGROUND = "android.permission.health.READ_HEALTH_DATA_IN_BACKGROUND"

  /** "available", or "absent" (no Health Connect on this phone, or one too old to use). */
  fun status(context: Context): String = try {
    if (Build.VERSION.SDK_INT >= 28 && HealthConnectClient.getSdkStatus(context) == HealthConnectClient.SDK_AVAILABLE) "available" else "absent"
  } catch (e: Exception) { "absent" }

  fun granted(context: Context): Set<String> = try {
    runBlocking { HealthConnectClient.getOrCreate(context).permissionController.getGrantedPermissions() }
  } catch (e: Exception) { emptySet() }

  /** What the granted types hold between `from` (a whole hour) and `to`. Throws when Android refuses. */
  fun read(context: Context, from: Long, to: Long): List<HealthItem> = runBlocking {
    val client = HealthConnectClient.getOrCreate(context)
    val granted = client.permissionController.getGrantedPermissions()
    val range = TimeRangeFilter.between(Instant.ofEpochMilli(from), Instant.ofEpochMilli(to))
    val out = mutableListOf<HealthItem>()
    if (SLEEP in granted) {
      var page: String? = null
      do {
        val r = client.readRecords(ReadRecordsRequest(SleepSessionRecord::class, range, pageToken = page))
        r.records.forEach {
          out.add(HealthItem("sleep", it.metadata.id, it.startTime.toEpochMilli(), it.endTime.toEpochMilli(), null))
        }
        page = r.pageToken
      } while (!page.isNullOrEmpty())
    }
    if (STEPS in granted) {
      // aggregated by Health Connect, so a phone and a watch counting the same walk count once
      client.aggregateGroupByDuration(AggregateGroupByDurationRequest(setOf(StepsRecord.COUNT_TOTAL), range, Duration.ofHours(1)))
        .forEach {
          val n = it.result[StepsRecord.COUNT_TOTAL] ?: 0L
          val start = it.startTime.toEpochMilli()
          if (n > 0) out.add(HealthItem("steps", start.toString(), start, start + 3_600_000L, n))
        }
    }
    out
  }
}
