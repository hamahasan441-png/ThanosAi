package ai.thanos.data.infinity

import ai.thanos.core.network.ObservationDto
import ai.thanos.core.network.ObservatoryFeedDto
import ai.thanos.core.network.ObservatorySnapshotDto
import ai.thanos.core.network.StreamEvent
import ai.thanos.core.network.jsonPairs
import ai.thanos.core.network.jsonString
import ai.thanos.core.network.jsonText
import ai.thanos.domain.infinity.Fact
import ai.thanos.domain.infinity.FeedPage
import ai.thanos.domain.infinity.Lane
import ai.thanos.domain.infinity.LiveRun
import ai.thanos.domain.infinity.LiveSignal
import ai.thanos.domain.infinity.LiveSnapshot
import ai.thanos.domain.infinity.LiveWorker
import ai.thanos.domain.infinity.Observation
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject

// M17: pure DTO -> domain mapping for the Live Cognition Observatory.

fun ObservationDto.toObservation(): Observation {
    val details = when (val d = detail) {
        null, is JsonNull -> emptyList()
        is JsonObject -> jsonPairs(d).filter { it.second != "—" && it.second.isNotEmpty() }.map { Fact(it.first, it.second) }
        else -> listOf(Fact("detail", jsonText(d)))
    }
    return Observation(
        id = id,
        source = source,
        lane = Lane.of(lane),
        laneWire = lane,
        at = at,
        title = title,
        status = status,
        executionId = jsonString(ref, "execution_id"),
        workflowId = jsonString(ref, "workflow_id"),
        recordId = jsonString(ref, "record_id"),
        recordKind = jsonString(ref, "kind"),
        details = details,
        detailWithheld = detailWithheld,
        cursor = cursor,
    )
}

fun ObservatorySnapshotDto.toSnapshot(): LiveSnapshot = LiveSnapshot(
    serverTime = serverTime,
    sources = sources,
    workers = workers.map { LiveWorker(it.id, it.hostname, it.status, it.heartbeatAgeS, it.alive) },
    aliveWorkers = aliveWorkers,
    executionsByStatus = executionsByStatus,
    activeRuns = activeRuns.map { LiveRun(it.executionId, it.workflowId, it.status, it.ageS) },
    recordsLastHour = knowledge?.recordsLastHour,
    byLaneLastHour = knowledge?.byLaneLastHour.orEmpty()
        .mapNotNull { (k, v) -> Lane.of(k)?.let { it to v } }.toMap(),
    latestRecordAgeS = knowledge?.latestRecordAgeS,
    liveTrading = liveTrading,
    streamsOpen = streamsOpen,
)

fun ObservatoryFeedDto.toFeedPage(): FeedPage =
    FeedPage(items.map { it.toObservation() }, cursor, serverTime, sources, more)

/** A stream event in domain terms; null for events the client does not use (unknown names). */
fun StreamEvent.toSignal(): LiveSignal? = when (this) {
    is StreamEvent.Hello -> LiveSignal.Hello(value.serverTime, value.cursor, value.sources, value.maxSeconds)
    is StreamEvent.Observation -> LiveSignal.Item(value.toObservation())
    is StreamEvent.Snapshot -> LiveSignal.Snapshot(value.toSnapshot())
    is StreamEvent.Heartbeat -> LiveSignal.Heartbeat(value.serverTime, value.cursor)
    is StreamEvent.End -> LiveSignal.End(value.reason, value.cursor)
    is StreamEvent.Error, is StreamEvent.Unknown -> null
}
