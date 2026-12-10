package ai.thanos.domain.infinity

/**
 * The cycle launch form: exactly the fields of the backend's CycleIn. The
 * checks repeat the backend's (pydantic bounds and InfinityRuntime.check_cross)
 * so a request that would be refused is not sent; the backend still decides.
 */
data class CycleForm(
    val datasets: List<String> = emptyList(),
    val kinds: List<String> = emptyList(),
    val crossSources: List<String> = emptyList(),
    val maxQuestions: String = "4",
    val seed: String = "0",
    /** M13: run each experiment as an isolated child process. */
    val isolated: Boolean = false,
    val parallelism: String = "1",
    /** M14: templates offered by the template kind; empty = every one the data can test. */
    val templates: List<String> = emptyList(),
)

data class CycleRequest(
    val datasets: List<String>,
    val maxQuestions: Int,
    val seed: Int,
    /** Null leaves the choice to the backend (its default kinds). */
    val kinds: List<String>?,
    val crossSources: List<String>,
    val parallelism: Int = 1,
    val isolation: String = "none",
    /** Null leaves the choice to the backend (every template the home dataset can test). */
    val templates: List<String>? = null,
)

fun validateCycle(form: CycleForm): Pair<CycleRequest?, List<String>> {
    val errors = mutableListOf<String>()
    if (form.datasets.isEmpty()) errors += "Choose at least one dataset."
    if (form.datasets.size > 6) errors += "A cycle takes at most 6 datasets."
    if (form.datasets.toSet().size != form.datasets.size) errors += "A dataset is listed twice."
    val mq = form.maxQuestions.trim().toIntOrNull()
    if (mq == null || mq !in 1..12) errors += "Questions per cycle must be a whole number from 1 to 12."
    val seed = form.seed.trim().toLongOrNull()
    if (seed == null || seed !in 0..Int.MAX_VALUE.toLong()) errors += "Seed must be a whole number from 0 to 2147483647."
    val unknown = form.kinds.filter { it !in InfinityVocabulary.questionKinds }
    if (unknown.isNotEmpty()) errors += "Unknown question kinds: ${unknown.joinToString()}."
    if (form.crossSources.size > 4) errors += "At most 4 cross-asset sources."
    val cross = "cross_asset" in form.kinds
    if (form.crossSources.isNotEmpty() && !cross) errors += "Cross sources need the cross_asset question kind."
    if (cross && form.crossSources.isEmpty()) errors += "The cross_asset kind needs at least one cross source."
    if (form.crossSources.any { it in form.datasets } || form.crossSources.toSet().size != form.crossSources.size) {
        errors += "A cross source must be another dataset, listed once."
    }
    val parallel = form.parallelism.trim().toIntOrNull()
    if (parallel == null || parallel !in 1..32) errors += "Parallel jobs must be a whole number from 1 to 32."
    if (parallel != null && parallel > 1 && !form.isolated) errors += "More than one parallel job needs isolated processes."
    // M14: CycleIn.templates (max 9, each once) and InfinityRuntime.check_templates.
    if (form.templates.isNotEmpty() && "template" !in form.kinds) errors += "Templates need the template question kind."
    if (form.templates.size > 9 || form.templates.toSet().size != form.templates.size) errors += "Each template at most once (9 at most)."
    if (errors.isNotEmpty()) return null to errors
    return CycleRequest(
        datasets = form.datasets,
        maxQuestions = mq!!,
        seed = seed!!.toInt(),
        kinds = form.kinds.distinct().ifEmpty { null },
        crossSources = form.crossSources,
        parallelism = parallel!!,
        isolation = if (form.isolated) "process" else "none",
        templates = form.templates.ifEmpty { null },
    ) to emptyList()
}

/** VerifyConfigIn; blank optional fields are left to the backend. */
data class VerifyForm(
    val alpha: String = "0.05",
    val permutations: String = "99",
    val cvFolds: String = "5",
    val cvPermutations: String = "49",
    val window: String = "20",
    val seed: String = "0",
    val maxRows: String = "",
    val holdoutId: String = "",
    val dataset: String = "",
)

data class VerifyRequest(
    val recordId: String,
    val alpha: Double,
    val permutations: Int,
    val cvFolds: Int,
    val cvPermutations: Int,
    val window: Int,
    val seed: Int,
    val maxRows: Int?,
    val holdoutId: String?,
    val dataset: String?,
)

fun validateVerify(recordId: String, form: VerifyForm): Pair<VerifyRequest?, List<String>> {
    val errors = mutableListOf<String>()
    fun int(text: String, name: String, range: IntRange): Int? {
        val v = text.trim().toIntOrNull()
        if (v == null || v !in range) errors += "$name must be a whole number from ${range.first} to ${range.last}."
        return v
    }
    if (recordId.length !in 3..40) errors += "The record id is not valid."
    val alpha = form.alpha.trim().toDoubleOrNull()
    if (alpha == null || alpha <= 0.0 || alpha > 0.1) errors += "Alpha must be above 0 and at most 0.1."
    val perms = int(form.permutations, "Permutations", 49..499)
    val folds = int(form.cvFolds, "CV folds", 3..10)
    val cvp = int(form.cvPermutations, "CV permutations", 49..199)
    val window = int(form.window, "Window", 5..100)
    val seed = int(form.seed, "Seed", 0..Int.MAX_VALUE)
    val maxRows = if (form.maxRows.isBlank()) null else int(form.maxRows, "Max rows", 2_000..200_000)
    val holdout = form.holdoutId.trim().ifEmpty { null }
    if (holdout != null && holdout.length > 40) errors += "The holdout id is too long."
    val dataset = form.dataset.trim().ifEmpty { null }
    if (dataset != null && (dataset.length > 200 || '@' !in dataset)) errors += "Dataset must be dataset_id@version."
    if (errors.isNotEmpty()) return null to errors
    return VerifyRequest(recordId, alpha!!, perms!!, folds!!, cvp!!, window!!, seed!!, maxRows, holdout, dataset) to emptyList()
}
