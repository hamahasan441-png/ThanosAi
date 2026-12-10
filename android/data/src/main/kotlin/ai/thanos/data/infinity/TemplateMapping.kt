package ai.thanos.data.infinity

import ai.thanos.core.network.TemplateCatalogueDto
import ai.thanos.core.network.TemplateDto
import ai.thanos.domain.infinity.Fact
import ai.thanos.domain.infinity.TemplateCatalogue
import ai.thanos.domain.infinity.TemplateView

fun templateView(t: TemplateDto) = TemplateView(
    id = t.id,
    discipline = t.discipline.replace('_', ' '),
    model = t.model,
    reference = t.reference,
    prediction = t.prediction,
    baseline = t.baseline,
    falsification = t.falsification,
    placebo = t.placebo,
    mapping = t.mapping.map { Fact(it.key, it.value) },
    requiredData = t.requiredData,
    testable = t.testableOnStoredOhlcv,
    // A template refused without a reason is still refused; the screen never shows it as runnable.
    notTestableReason = if (t.testableOnStoredOhlcv) null else t.notTestableReason ?: "the backend gave no reason",
    verifiableByM9 = t.verifiableByM9,
    limitations = t.limitations,
)

/** GET /infinity/templates, in the backend's order. */
fun templateCatalogue(dto: TemplateCatalogueDto) = TemplateCatalogue(dto.version, dto.templates.map(::templateView), dto.note)
