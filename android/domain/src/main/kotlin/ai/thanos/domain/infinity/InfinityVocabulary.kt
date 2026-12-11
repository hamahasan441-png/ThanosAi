package ai.thanos.domain.infinity

/**
 * How backend vocabulary is shown. Labels are the backend's own words; the
 * tone only picks a colour. Emerald (Verified) is reserved for evidence that
 * passed verification, never for "the request worked".
 */
object InfinityVocabulary {
    /** The verdicts and their meaning, from docs/INFINITY_VALIDATION_STANDARD.md and Verifier.verdict. */
    val verdictMeaning: Map<String, String> = mapOf(
        "robust_under_stress" to "Every applicable verification stage passed and sensitivity is stable. " +
            "Still observational dependence, not causation, and not a trading signal.",
        "supported_not_robust" to "Integrity, leakage, the holdout (if evaluated) and sensitivity passed, but " +
            "purged CV, reliability, the adversarial controls or an M10 gate did not.",
        "fragile" to "Survives the base test, but sensitivity is fragile or parameter-dependent: " +
            "the result depends on analysis choices.",
        "inconclusive" to "A claimed direction was not established, or fewer than 60% of sensitivity " +
            "variants could be computed.",
        "rejected_directional" to "Only magnitude dependence holds; no direction can be claimed.",
        "rejected" to "Integrity or leakage failed, the base test fails on the research region, " +
            "or the untouched holdout rejected it.",
        "out_of_sample_supported" to "M22 template verifier: integrity, reproduction and the placebo passed, " +
            "and the template's statistic, with thresholds and coefficients fixed from the research rows, " +
            "held on the forward holdout. No stress suite and no costs, so never robust_under_stress; " +
            "not a trading signal.",
    )

    /** "template" when a verification was run by the M22 template verifier (model_test records). */
    fun verificationMethod(m: String): String = if (m == "template") "M22 template verifier" else "M9 verifier"

    fun verdict(v: String): Badge = Badge(
        v,
        when (v) {
            "robust_under_stress" -> Tone.Verified
            "out_of_sample_supported" -> Tone.Info
            "supported_not_robust", "fragile", "inconclusive" -> Tone.Uncertain
            "rejected", "rejected_directional" -> Tone.Failure
            else -> Tone.Neutral
        },
    )

    fun grade(g: String): Badge = Badge(
        g.ifEmpty { "not_graded" },
        when (g) {
            "robust_under_adversarial_testing" -> Tone.Verified
            "out_of_sample_validated", "walk_forward_validated", "statistically_supported" -> Tone.Info
            "experimental", "preliminary" -> Tone.Advanced
            "inconclusive", "requires_more_data" -> Tone.Uncertain
            "rejected" -> Tone.Failure
            else -> Tone.Neutral
        },
    )

    fun classification(c: String): Badge = Badge(
        c,
        when (c) {
            "robust_under_stress", "independently_validated" -> Tone.Verified
            "reproduced", "statistically_interesting" -> Tone.Info
            "newly_generated", "syntactically_novel", "structurally_novel" -> Tone.Advanced
            "inconclusive" -> Tone.Uncertain
            "rejected" -> Tone.Failure
            else -> Tone.Neutral
        },
    )

    /** A cycle's per-finding status (validation.status / relation.status). */
    fun status(s: String): Badge = Badge(
        s.ifEmpty { "unknown" },
        when (s) {
            "statistically_interesting", "reproduced" -> Tone.Info
            "inconclusive" -> Tone.Uncertain
            "rejected" -> Tone.Failure
            else -> Tone.Neutral
        },
    )

    fun conclusion(c: String): Tone = when (c) {
        "supported" -> Tone.Info
        "rejected" -> Tone.Failure
        else -> Tone.Uncertain
    }

    fun stage(done: Boolean, passed: Boolean?): StageStatus = when {
        !done -> StageStatus.Pending
        passed == true -> StageStatus.Passed
        passed == false -> StageStatus.Failed
        else -> StageStatus.NotApplicable
    }

    fun stageTone(s: StageStatus): Tone = when (s) {
        StageStatus.Passed -> Tone.Verified
        StageStatus.Failed -> Tone.Failure
        StageStatus.NotApplicable -> Tone.Neutral
        StageStatus.Pending -> Tone.Uncertain
    }

    /** Phase 10 run states. */
    fun runState(status: String): HealthState = when (status) {
        "running", "retrying", "waiting", "waiting_approval" -> HealthState.Running
        "queued", "pending" -> HealthState.Queued
        "paused" -> HealthState.Paused
        "failed", "timed_out" -> HealthState.Failed
        "completed" -> HealthState.Completed
        "cancelled" -> HealthState.Cancelled
        else -> HealthState.Unknown
    }

    private val pausable = setOf("queued", "running", "waiting", "waiting_approval", "retrying")
    private val terminal = setOf("completed", "failed", "cancelled", "timed_out")

    fun canPause(status: String) = status in pausable
    fun canResume(status: String) = status == "paused"
    fun canCancel(status: String) = status.isNotEmpty() && status !in terminal
    fun isTerminal(status: String) = status in terminal

    fun healthTone(s: HealthState): Tone = when (s) {
        HealthState.Operational, HealthState.Completed -> Tone.Info
        HealthState.Running, HealthState.Queued -> Tone.Advanced
        HealthState.Degraded, HealthState.Paused, HealthState.NotConfigured, HealthState.Unknown,
        HealthState.Cancelled -> Tone.Uncertain
        HealthState.Unavailable, HealthState.Failed -> Tone.Failure
    }

    fun holdoutTone(s: HoldoutState): Tone = when (s) {
        HoldoutState.Untouched -> Tone.Info
        HoldoutState.Accessed -> Tone.Advanced
        HoldoutState.Exhausted -> Tone.Uncertain
        HoldoutState.Invalid -> Tone.Failure
    }

    /** Question kinds POST /infinity/cycles accepts (CycleIn.QuestionKind in backend/app/api/v1/infinity.py). */
    val questionKinds = listOf("information", "dynamics", "equation", "cross_asset", "regime", "anomaly", "template")

    /** The kinds a cycle runs when ``kinds`` is omitted (engine.KINDS default). */
    val defaultKinds = listOf("information", "dynamics", "equation")

    val kindMeaning: Map<String, String> = mapOf(
        "information" to "MI and transfer entropy between an instrument's own state and its next bar",
        "dynamics" to "sparse regression of next-bar quantities on the instrument's state",
        "equation" to "symbolic regression (dimension-checked genetic programming)",
        "cross_asset" to "does another instrument's state at the close of bar t add information beyond the instrument's own?",
        "regime" to "does a regime label, or a relation inside one regime, carry information?",
        "anomaly" to "do anomaly scores at t carry information about bar t+1? (magnitude only)",
        "template" to "does a model from physics, control or game theory, fixed in advance with its predicted sign, describe the series?",
    )

    /** hypothesis.CLASSIFICATIONS; GET /infinity/hypotheses refuses any other filter. */
    val classifications = listOf(
        "newly_generated", "syntactically_novel", "structurally_novel", "statistically_interesting", "reproduced",
        "independently_validated", "robust_under_stress", "economically_relevant", "rejected", "inconclusive",
    )

    /** Statement shown wherever a dependence is displayed. */
    const val NotCausal = "Statistical dependence between series, measured in nats. It is not causation, " +
        "not a forecast and not a trading signal."
}

private val utcFormat = java.time.format.DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm 'UTC'")
    .withZone(java.time.ZoneOffset.UTC)

/** Every timestamp in Infinity is epoch seconds; shown in UTC, the convention of the stored bars. */
fun formatUtc(epochSeconds: Double?): String =
    if (epochSeconds == null || epochSeconds <= 0.0) "—"
    else utcFormat.format(java.time.Instant.ofEpochMilli((epochSeconds * 1000).toLong()))

/** A backend number for display; null (not sent) shows as a dash, never as zero. Same rules as core:network formatNumber. */
fun formatNumberOrDash(v: Double?): String = when {
    v == null -> "—"
    v.isNaN() -> "NaN"
    v == 0.0 -> "0"
    kotlin.math.abs(v) >= 1000 -> String.format(java.util.Locale.ROOT, "%.0f", v)
    kotlin.math.abs(v) >= 1 -> String.format(java.util.Locale.ROOT, "%.3f", v).trimEnd('0').trimEnd('.')
    kotlin.math.abs(v) >= 0.001 -> String.format(java.util.Locale.ROOT, "%.4f", v).trimEnd('0').trimEnd('.')
    else -> String.format(java.util.Locale.ROOT, "%.2e", v)
}
