package ai.thanos.data.infinity

import ai.thanos.core.network.RecordDetailDto
import ai.thanos.core.network.VerificationDetailDto
import ai.thanos.core.network.VerificationListDto
import ai.thanos.core.network.infinityJson
import ai.thanos.domain.infinity.ChartSpec
import ai.thanos.domain.infinity.InfinityVocabulary
import ai.thanos.domain.infinity.StageStatus
import ai.thanos.domain.infinity.Tone
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

// Inputs are the unedited CP-035 bodies in core/network/src/test/resources/infinity/m22.
class TemplateVerificationMappingTest {
    private inline fun <reified T> fixture(name: String): T =
        infinityJson.decodeFromString(requireNotNull(javaClass.classLoader.getResource("infinity/m22/$name")).readText())

    @Test
    fun templateRowsUseTheTemplateStagesAndTheUnionOfVerdicts() {
        val (rows, overview) = verificationRows(fixture<VerificationListDto>("verifications_template.json"))
        val row = rows.single()
        assertEquals("template", row.method)
        assertEquals(listOf("integrity", "reproduction", "placebo", "holdout"), row.stages.map { it.name })
        assertTrue(row.stages.all { it.status == StageStatus.Passed })
        assertEquals(8, overview.stageNames.size)
        assertEquals(listOf("integrity", "reproduction", "placebo", "holdout"), overview.templateStageNames)
        assertTrue("out_of_sample_supported" in overview.verdictNames && "robust_under_stress" in overview.verdictNames)
        assertEquals(overview.verdictNames.distinct(), overview.verdictNames)
        assertEquals(Tone.Info, row.verdict.tone)
    }

    @Test
    fun aTemplateReportShowsItsOwnSectionAndNoEmptyM9Ones() {
        val d = verificationDetail(fixture<VerificationDetailDto>("verification_template.json"))
        assertEquals("template", d.method)
        assertEquals(4, d.stages.size)
        assertEquals("out_of_sample_supported", d.verdict!!.text)
        assertEquals(Tone.Info, d.verdict!!.tone)
        assertTrue(d.verdictMeaning!!.contains("never robust_under_stress"))
        val titles = d.sections.map { it.title }
        assertTrue("Template test" in titles && "Untouched holdout" in titles && "Provenance and reproduction" in titles)
        assertFalse("Reliability" in titles || "Effect, intervals and FDR" in titles)
        val t = d.sections.first { it.title == "Template test" }
        assertEquals(listOf("integrity passed", "reproduction passed", "placebo passed", "holdout passed"), t.badges.map { it.text })
        assertEquals("physics.multifractality", t.facts.first { it.label == "Template" }.value)
        assertEquals("17543", t.facts.first { it.label == "Research rows" }.value)
        assertTrue(t.facts.any { it.label == "fixed value_train" })
        assertTrue(t.paragraphs.any { "never assigns robust_under_stress" in it })
        val holdout = d.sections.first { it.title == "Untouched holdout" }
        assertTrue(holdout.paragraphs.any { "never receives holdout observations" in it })
        assertEquals("M22 template verifier", InfinityVocabulary.verificationMethod(d.method))
    }

    @Test
    fun anInterestingPhysicsRecordCanBeVerifiedAndKeepsSixteenSections() {
        val record = fixture<RecordDetailDto>("record_template_interesting.json")
        val verification = fixture<VerificationDetailDto>("verification_template.json")
        assertEquals(record.record.recordId, verification.report!!.payload.recordId)
        val rows = verificationRows(fixture<VerificationListDto>("verifications_template.json")).first
        val detail = findingDetail(record.record, record.verified, null, null, rows, verification, emptyList())
        assertEquals("model_test", detail.kind)
        assertTrue(detail.canVerify)
        assertEquals((1..16).toList(), detail.sections.map { it.title.substringBefore('.').toInt() })
        assertEquals("10. Template test", detail.sections[9].title)
        val spec = detail.sections[3]
        assertTrue(spec.paragraphs.any { "M22 template verifier" in it && "never robust_under_stress" in it })
        assertEquals("out_of_sample_supported", detail.sections[14].badges.first().text)
        assertEquals("evaluated", detail.sections[11].badges.single().text)
    }

    @Test
    fun theGp2FrontIsListedAndDrawnInTheSpecificationSection() {
        val record = fixture<RecordDetailDto>("record_equation_gp.json")
        val detail = findingDetail(record.record, record.verified, null, null, emptyList(), null, emptyList())
        assertEquals(16, detail.sections.size)
        assertTrue(detail.canVerify)
        val spec = detail.sections[3]
        val front = spec.facts.filter { it.label.startsWith("Pareto c=") }
        assertEquals(5, front.size)
        assertEquals("Pareto c=3 (selected)", front.single { it.label.endsWith("(selected)") }.label)
        assertTrue(front.first { it.label == "Pareto c=3 (selected)" }.value.startsWith("(rv20 + absret); validation loss"))
        // The raw front is not repeated as one JSON fact.
        assertFalse(spec.facts.any { it.label == "pareto_front" || it.label == "selection" })
        assertNotNull(spec.facts.firstOrNull { it.label == "Selection" })
        val chart = spec.charts.filterIsInstance<ChartSpec.Bars>().single()
        assertEquals(listOf("c=1", "c=2", "c=3 ✓", "c=4", "c=8"), chart.bars.map { it.first })
        assertTrue(spec.paragraphs.any { "Pareto front" in it })
    }

    @Test
    fun aModelTestIsOnlyVerifiableWhenTheBackendWouldTakeIt() {
        val record = fixture<RecordDetailDto>("record_template_interesting.json").record
        val t = ai.thanos.core.network.jsonObject(record.payload, "template")
        val m = ai.thanos.core.network.jsonObject(record.payload, "model")
        assertTrue(templateVerifiable("model_test", t, m))
        assertFalse(templateVerifiable("equation", t, m))
        assertFalse(templateVerifiable("model_test", null, m))
    }
}
