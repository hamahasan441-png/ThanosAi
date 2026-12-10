package ai.thanos.data.infinity

import ai.thanos.core.network.ComputeDto
import ai.thanos.core.network.ComputeRecentDto
import ai.thanos.core.network.formatNumber
import ai.thanos.domain.infinity.ComputeRunView
import ai.thanos.domain.infinity.ComputeView
import ai.thanos.domain.infinity.Fact
import ai.thanos.domain.infinity.Tone

private fun mb(v: Int?): String = v?.let { "$it MB" } ?: "unknown"

private fun seconds(v: Double?): String = v?.let { "${formatNumber(it)} s" } ?: "not reported"

/** GET /infinity/compute. Nothing measured is invented: missing values read "unknown". */
fun computeView(dto: ComputeDto): ComputeView {
    val h = dto.host
    val host = buildList {
        add(Fact("CPUs", h.cpus?.toString() ?: "unknown"))
        add(Fact("Memory", mb(h.memoryMb)))
        h.cgroupMemoryLimitMb?.let { add(Fact("Container memory limit", mb(it))) }
        h.cgroupCpuQuota?.let { add(Fact("Container CPU quota", formatNumber(it))) }
        if (h.measuredBy.isNotBlank()) add(Fact("Measured by", h.measuredBy))
    }
    val gpu = if (h.gpu.supported) "Supported" else "Not supported. ${h.gpu.note}".trim()
    val isolation = listOf(
        Fact("Isolated processes", if (dto.isolation.available) "available" else "unavailable"),
        Fact("Mechanism", dto.isolation.detail.ifBlank { "unknown" }),
        Fact("Boundary", dto.isolation.boundary.ifBlank { "unknown" }),
    )
    val j = dto.jobLimits
    val limits = listOf(
        Fact("Parallel jobs (pool)", "${dto.pool.maxParallel} ${dto.pool.scope}".trim()),
        Fact("Pool memory budget", mb(dto.pool.memoryBudgetMb)),
        Fact("Per job", "${formatNumber(j.cpuSeconds)} CPU s · ${j.memoryMb} MB · ${formatNumber(j.wallSeconds)} s wall · " +
            "${j.threads} thread(s) · ${j.maxOutputMb} MB result"),
        Fact("Cycle budget", "${formatNumber(dto.cycleSeconds)} s"),
    )
    val u = dto.usage
    val quota = buildList {
        add(Fact("Active cycles", u?.let { "${it.activeRuns} of ${dto.quota.maxActiveRuns}" } ?: "not available"))
        add(Fact("CPU charged in 24 h",
            u?.let { "${formatNumber(it.chargedCpuSeconds24h)} of ${formatNumber(dto.quota.cpuSecondsPerDay)} s" } ?: "not available"))
        u?.let { add(Fact("Cycles in 24 h", it.runs24h.toString())) }
    }
    return ComputeView(
        host = host,
        gpu = gpu,
        isolationAvailable = dto.isolation.available,
        isolation = isolation,
        limits = limits,
        quota = quota,
        maxParallel = dto.pool.maxParallel,
        recent = dto.recentCycles.map(::computeRun),
        ledgerNote = dto.ledger,
    )
}

fun computeRun(r: ComputeRecentDto): ComputeRunView {
    val c = r.compute
    val (summary, tone) = when {
        c == null -> "Not reported yet (the cycle has not finished)" to Tone.Neutral
        c.mode == "in_process" -> "In the worker, one experiment at a time" to Tone.Neutral
        else -> {
            val parts = listOf(
                "${c.succeeded ?: 0} of ${c.jobs ?: 0} jobs succeeded",
                "parallelism ${c.parallelism}",
                "CPU ${seconds(c.cpuSecondsReported)}" + ((c.unreportedJobs ?: 0).takeIf { it > 0 }?.let { " (+$it unreported)" } ?: ""),
                "peak ${c.maxRssMb?.let { "${formatNumber(it)} MB" } ?: "unknown"}",
                "wall ${seconds(c.wallSeconds)}",
            ) + listOfNotNull((c.skipped ?: 0).takeIf { it > 0 }?.let { "$it skipped for time" })
            val text = (if (c.incomplete) "Incomplete: " else "Isolated processes: ") + parts.joinToString(" · ")
            text to (if (c.incomplete) Tone.Failure else Tone.Info)
        }
    }
    return ComputeRunView(
        workflowRunId = r.workflowRunId,
        status = r.status,
        charged = r.chargeCpuSeconds?.let { "${formatNumber(it)} CPU s charged" } ?: "no charge recorded",
        summary = summary,
        tone = tone,
        failures = c?.failed.orEmpty().map { "${it.question} · ${it.method}: ${it.status}${if (it.error.isNotBlank()) " (${it.error})" else ""}" },
    )
}
