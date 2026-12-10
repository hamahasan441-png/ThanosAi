package ai.thanos.domain.infinity

/**
 * One M14 model template from GET /infinity/templates: a model from physics,
 * control or game theory written as one pre-specified, falsifiable claim.
 * The data only refits its coefficients; the theory fixes its form and sign.
 */
data class TemplateView(
    val id: String,
    val discipline: String,
    val model: String,
    val reference: String,
    val prediction: String,
    val baseline: String,
    val falsification: String,
    val placebo: String,
    val mapping: List<Fact>,
    val requiredData: List<String>,
    /** False when stored OHLCV bars cannot test it; [notTestableReason] says why. */
    val testable: Boolean,
    val notTestableReason: String?,
    /** Only templates whose claim is one linear equation; the others are model_test records. */
    val verifiableByM9: Boolean,
    val limitations: List<String>,
)

data class TemplateCatalogue(val version: String, val templates: List<TemplateView>, val note: String)
