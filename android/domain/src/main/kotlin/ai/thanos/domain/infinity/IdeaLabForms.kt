package ai.thanos.domain.infinity

/**
 * The idea form: the fields of the backend's IdeaIn. Lists are typed one item
 * per line. The checks repeat the backend's bounds (title and description
 * required, lengths, at most 20 list items) so a request that would be
 * refused is not sent; the backend still decides.
 */
data class IdeaDraft(
    val title: String = "",
    val description: String = "",
    val market: String = "",
    val timeframe: String = "",
    val domain: String = "",
    val expectedRelationship: String = "",
    val expression: String = "",
    val feature: String = "",
    val observations: String = "",
    val assumptions: String = "",
    val alternatives: String = "",
    val dataPreference: String = "",
    val instructions: String = "",
)

data class IdeaInput(
    val title: String,
    val description: String,
    val market: String?,
    val timeframe: String?,
    val domain: String?,
    val expectedRelationship: String?,
    val expression: String?,
    val feature: String?,
    val observations: List<String>,
    val assumptions: List<String>,
    val alternatives: List<String>,
    val dataPreference: String?,
    val instructions: String?,
)

private fun lines(s: String) = s.lines().map { it.trim() }.filter { it.isNotEmpty() }

private fun opt(s: String) = s.trim().ifEmpty { null }

fun validateIdea(d: IdeaDraft): Pair<IdeaInput?, List<String>> {
    val errors = mutableListOf<String>()
    if (d.title.isBlank()) errors += "A title is required."
    if (d.description.isBlank()) errors += "A description is required."
    if (d.title.length > 300) errors += "The title is longer than 300 characters."
    if (d.description.length > 4000) errors += "The description is longer than 4000 characters."
    if (d.market.trim().length > 64) errors += "The market is longer than 64 characters."
    val tf = d.timeframe.trim().uppercase()
    if (tf.isNotEmpty() && tf !in IdeaVocabulary.Timeframes) {
        errors += "Timeframe must be one of ${IdeaVocabulary.Timeframes.joinToString()} or left empty."
    }
    for ((name, text) in listOf("Observations" to d.observations, "Assumptions" to d.assumptions, "Alternatives" to d.alternatives)) {
        if (lines(text).size > 20) errors += "$name: at most 20 lines."
    }
    if (d.expression.length > 1000) errors += "The expression is longer than 1000 characters."
    if (errors.isNotEmpty()) return null to errors
    return IdeaInput(
        title = d.title.trim(),
        description = d.description.trim(),
        market = opt(d.market)?.uppercase(),
        timeframe = tf.ifEmpty { null },
        domain = opt(d.domain),
        expectedRelationship = opt(d.expectedRelationship),
        expression = opt(d.expression),
        feature = opt(d.feature),
        observations = lines(d.observations),
        assumptions = lines(d.assumptions),
        alternatives = lines(d.alternatives),
        dataPreference = opt(d.dataPreference),
        instructions = opt(d.instructions),
    ) to emptyList()
}

/** Answers to a candidate's open questions; every listed question must be answered. */
fun validateFormalize(candidate: Candidate, answers: Map<String, String>, datasets: List<String>): List<String> {
    val errors = mutableListOf<String>()
    if (!candidate.testableNow) errors += "This candidate cannot be tested by the current engines: ${candidate.notTestableReason ?: "no engine"}."
    val missing = candidate.clarificationsNeeded.filter { answers[it].isNullOrBlank() }
    if (missing.isNotEmpty()) errors += "Answer ${missing.joinToString()} first; nothing is assumed for you."
    if (datasets.isEmpty()) errors += "Choose at least one stored dataset."
    if (datasets.size > 6) errors += "At most 6 datasets."
    return errors
}

/** What a revision changes; null means unchanged. A cleared field is sent as empty. */
data class IdeaChanges(
    val title: String? = null,
    val description: String? = null,
    val market: String? = null,
    val timeframe: String? = null,
    val domain: String? = null,
    val expectedRelationship: String? = null,
    val expression: String? = null,
    val feature: String? = null,
    val observations: List<String>? = null,
    val assumptions: List<String>? = null,
    val alternatives: List<String>? = null,
    val dataPreference: String? = null,
    val instructions: String? = null,
) {
    val isEmpty: Boolean get() = this == IdeaChanges()
}

/** The fields of [after] that differ from the draft the edit started from. */
fun ideaChanges(before: IdeaDraft, after: IdeaInput): IdeaChanges {
    val b = validateIdea(before).first
    fun s(old: String?, new: String?): String? = if ((old ?: "") == (new ?: "")) null else new ?: ""
    fun l(old: List<String>?, new: List<String>): List<String>? = if ((old ?: emptyList()) == new) null else new
    return IdeaChanges(
        title = s(b?.title, after.title),
        description = s(b?.description, after.description),
        market = s(b?.market, after.market),
        timeframe = s(b?.timeframe, after.timeframe),
        domain = s(b?.domain, after.domain),
        expectedRelationship = s(b?.expectedRelationship, after.expectedRelationship),
        expression = s(b?.expression, after.expression),
        feature = s(b?.feature, after.feature),
        observations = l(b?.observations, after.observations),
        assumptions = l(b?.assumptions, after.assumptions),
        alternatives = l(b?.alternatives, after.alternatives),
        dataPreference = s(b?.dataPreference, after.dataPreference),
        instructions = s(b?.instructions, after.instructions),
    )
}
