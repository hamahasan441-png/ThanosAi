package ai.thanos.core.network

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

// resources/infinity/m22/*.json are unedited bodies from the CP-035 capture run
// (2026-12-11, auth disabled, loopback): BTCUSDT H1 with a forward holdout from
// 2025-01-01, an M21 multifractality record verified through POST
// /infinity/verifications and the worker, and a GP-2 equation record from a cycle
// on the research rows.
class TemplateVerificationDtoTest {
    private fun body(name: String): String =
        requireNotNull(javaClass.classLoader.getResource("infinity/m22/$name")) { name }.readText()

    @Test
    fun aTemplateVerificationCarriesItsOwnStagesAndNeverTheM9Verdict() {
        val d = infinityJson.decodeFromString(VerificationDetailDto.serializer(), body("verification_template.json"))
        assertEquals("template", d.progress.method)
        assertEquals(listOf("integrity", "reproduction", "placebo", "holdout"), d.progress.stages.map { it.stage })
        assertTrue(d.progress.stages.all { it.done && it.passed == true })
        val rep = requireNotNull(d.report)
        val p = rep.payload
        assertEquals("template", p.method)
        assertEquals("out_of_sample_supported", p.verdict)
        assertEquals("out_of_sample_validated", rep.evidenceGrade)
        assertTrue("robust_under_stress" in p.neverAssigned)
        assertEquals(setOf("integrity", "reproduction", "placebo", "holdout"), p.stages.keys)
        val e = p.evidence
        assertEquals("physics.multifractality", jsonString(e.template, "id"))
        assertEquals("statistically_interesting", jsonString(e.researchResult, "status"))
        assertEquals(17543.0, jsonDouble(e.researchResult, "rows"))
        assertEquals(21.0, jsonDouble(e.cycle, "seed"))
        val h = requireNotNull(e.holdout)
        assertEquals("evaluated", h.status)
        assertEquals(true, h.passed)
        assertEquals(16776.0, jsonDouble(h.result, "rows"))
        assertEquals(1735689600.0, jsonDouble(h.result, "first_bar"))
        // The holdout result is an aggregate: no field carries an observation.
        assertTrue(h.result!!.keys.none { it in setOf("close", "bars", "prices", "observations") })
        // An M9 report has no method field and keeps "m9".
        assertNull(e.sensitivity)
        assertTrue(d.verified == true)
    }

    @Test
    fun theListAddsTheTemplateVocabularyAndTheMethodPerRow() {
        val l = infinityJson.decodeFromString(VerificationListDto.serializer(), body("verifications_template.json"))
        assertEquals(listOf("integrity", "reproduction", "placebo", "holdout"), l.templateStages)
        assertEquals(listOf("out_of_sample_supported", "rejected", "inconclusive"), l.templateVerdicts)
        assertEquals(8, l.stages.size)
        val row = l.verifications.single()
        assertEquals("template", row.method)
        assertEquals("out_of_sample_supported", row.verdict)
        // An older body without the field decodes as an M9 row.
        val old = infinityJson.decodeFromString(VerificationSummaryDto.serializer(), """{"run_id":"vr_x","verdict":"fragile"}""")
        assertEquals("m9", old.method)
    }

    @Test
    fun aGp2EquationKeepsItsParetoFront() {
        val r = infinityJson.decodeFromString(RecordDetailDto.serializer(), body("record_equation_gp.json"))
        val eq = requireNotNull(jsonObject(r.record.payload, "equation"))
        assertEquals("genetic_programming", jsonString(eq, "method"))
        val front = (eq["pareto_front"] as JsonArray).map { it as JsonObject }
        assertEquals(listOf(1.0, 2.0, 3.0, 4.0, 8.0), front.map { jsonDouble(it, "complexity") })
        assertEquals("(rv20 + absret)", jsonString(front.single { jsonBool(it, "selected") == true }, "structure"))
        assertTrue(jsonString(eq, "selection")!!.startsWith("PySR score"))
        // The selected tree has no constant, so there was nothing to refine.
        assertTrue(eq["refinement"] == null || eq["refinement"].toString() == "null")
    }
}
