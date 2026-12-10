package ai.thanos.data.infinity

import ai.thanos.core.network.ApiFailure
import ai.thanos.core.network.CycleListDto
import ai.thanos.core.network.HoldoutListDto
import ai.thanos.core.network.InfinityHypothesisListDto
import ai.thanos.core.network.RecordDetailDto
import ai.thanos.core.network.VerificationDetailDto
import ai.thanos.core.network.VerificationListDto
import ai.thanos.core.network.infinityJson
import ai.thanos.core.network.jsonObject
import ai.thanos.domain.infinity.ChartSpec
import ai.thanos.domain.infinity.HoldoutState
import ai.thanos.domain.infinity.ProblemKind
import ai.thanos.domain.infinity.StageStatus
import ai.thanos.domain.infinity.Tone
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

// Inputs are the trimmed real responses in core/network/src/test/resources/infinity.
class InfinityMappingTest {
    private inline fun <reified T> fixture(name: String): T =
        infinityJson.decodeFromString(requireNotNull(javaClass.classLoader.getResource("infinity/$name")).readText())

    @Test
    fun computeStatusShowsMeasuredValuesAndNoGpuClaim() {
        val v = computeView(fixture<ai.thanos.core.network.ComputeDto>("compute.json"))
        assertTrue(v.gpu.startsWith("Not supported"))
        assertTrue(v.isolationAvailable)
        assertEquals("4", v.host.first { it.label == "CPUs" }.value)
        assertTrue(v.isolation.first { it.label == "Boundary" }.value.contains("not a sandbox"))
        assertEquals("0 of 4", v.quota.first { it.label == "Active cycles" }.value)
        val run = v.recent.single()
        assertEquals(ai.thanos.domain.infinity.Tone.Info, run.tone)
        assertTrue(run.summary.startsWith("Isolated processes: 2 of 2 jobs succeeded"))
        assertTrue(run.failures.isEmpty())
        // a failed job is shown, never folded into a success count
        val failed = computeRun(
            ai.thanos.core.network.ComputeRecentDto(
                "wfx_1", "completed", 1.0, 70.0,
                ai.thanos.core.network.CycleComputeDto(
                    mode = "isolated_processes", parallelism = 2, jobs = 2, succeeded = 1, incomplete = true,
                    failed = listOf(ai.thanos.core.network.ComputeFailureDto("q1", "sparse_regression", "memory_limit", "MemoryError")),
                ),
            ),
        )
        assertEquals(ai.thanos.domain.infinity.Tone.Failure, failed.tone)
        assertTrue(failed.summary.startsWith("Incomplete: 1 of 2"))
        assertEquals("q1 · sparse_regression: memory_limit (MemoryError)", failed.failures.single())
        assertTrue(computeRun(ai.thanos.core.network.ComputeRecentDto("wfx_2", "running")).summary.startsWith("Not reported"))
    }

    @Test
    fun cycleSummaryKeepsTheClockCheckAndKinds() {
        val c = cycleSummary(fixture<CycleListDto>("cycles.json").cycles[0])
        assertEquals(listOf("cross_asset"), c.kinds)
        val clock = c.clock.single()
        assertEquals(listOf(-2, -1, 0, 1, 2), clock.points.map { it.first })
        assertEquals(0, clock.strongestLag)
        assertTrue(c.controls.startsWith("12 negative controls tested; none passed wrongly"))
        assertTrue(c.holdoutCuts.all { "2024-07-01 00:00 UTC" in it.value })
    }

    @Test
    fun hypothesesExposeTheirRelation() {
        val h = fixture<InfinityHypothesisListDto>("hypotheses.json").hypotheses.map(::hypothesisRow)
        val r = h.first().relation!!
        assertEquals("cross_asset", r.kind)
        assertEquals("xa.BTCUSDT.rv20", r.source)
        assertEquals(2, r.lag)
        assertNull(r.conditionFeature)
        assertEquals(Tone.Uncertain, h.first().status.tone)
        // A hypothesis written before M11 names its regime level only in its statement.
        val evidence = fixture<VerificationDetailDto>("verification.json").report!!.payload.evidence
        val old = infinityJson.decodeFromJsonElement(ai.thanos.core.network.InfinityHypothesisDto.serializer(), evidence.hypothesis!!)
        val rel = relationOf(old)!!
        assertEquals("regime.vol", rel.conditionFeature)
        assertEquals("low", rel.conditionLevel)
    }

    @Test
    fun verificationDetailShowsBackendStagesAndVerdict() {
        val d = verificationDetail(fixture("verification.json"))
        assertEquals(8, d.stages.size)
        assertEquals(StageStatus.NotApplicable, d.stages.first { it.name == "sign" }.status)
        assertEquals(StageStatus.Failed, d.stages.first { it.name == "reliability" }.status)
        assertEquals("supported_not_robust", d.verdict!!.text)
        assertEquals(listOf("reliability not passed"), d.reasons)
        assertNotNull(d.verdictMeaning)
        assertNull(d.execution)
        val titles = d.sections.map { it.title }
        assertTrue("Untouched holdout" in titles && "Provenance and reproduction" in titles)
        val interval = d.sections.flatMap { it.charts }.filterIsInstance<ChartSpec.Interval>().single()
        assertTrue(interval.lo < interval.estimate && interval.estimate < interval.hi)
        val list = verificationRows(fixture<VerificationListDto>("verifications.json"))
        assertEquals(8, list.second.stageNames.size)
        assertEquals(list.second.stageNames, list.first.first().stages.map { it.name })
    }

    @Test
    fun holdoutStatesFollowTheRegistry() {
        val h = fixture<HoldoutListDto>("holdouts.json").holdouts
        val v = holdoutView(h.first())
        assertEquals(HoldoutState.Accessed, v.state)
        assertEquals(9, v.used)
        assertEquals(3, v.left)
        assertTrue(v.protected)
        assertEquals(HoldoutState.Exhausted, holdoutView(h.first().copy(budgetLeft = 0)).state)
        assertEquals(HoldoutState.Invalid, holdoutView(h.first().copy(status = "invalidated")).state)
        assertEquals(HoldoutState.Untouched, holdoutView(h.first().copy(distinctConfigurations = 0, accesses = emptyList())).state)
        // The view holds counts, hashes and the access log: no field can carry an observation.
        val names = v.javaClass.declaredFields.map { it.name }.toSet()
        assertFalse(names.any { it in setOf("bars", "close", "open", "high", "low", "observations", "prices") })
    }

    @Test
    fun findingDetailHasSixteenSectionsAndFlagsAMislinkedHypothesis() {
        val record = fixture<RecordDetailDto>("record.json")
        val verification = fixture<VerificationDetailDto>("verification.json")
        val rows = verificationRows(fixture<VerificationListDto>("verifications.json")).first
            .filter { it.recordId == record.record.recordId }
        val detail = findingDetail(
            record = record.record,
            verified = record.verified,
            hypothesis = verification.report!!.payload.evidence.hypothesis,
            question = null,
            verifications = rows,
            latest = verification,
            contradictions = emptyList(),
        )
        assertEquals((1..16).toList(), detail.sections.map { it.title.substringBefore('.').toInt() })
        // Real CP-022 data: the "high" finding is linked to the "low" hypothesis (fixed in M11 for new cycles).
        assertTrue(detail.sections[2].warnings.single().contains("different regime level"))
        assertTrue(detail.sections[3].paragraphs.any { "not causation" in it })
        val holdout = detail.sections.first { it.title.startsWith("12.") }
        assertTrue(holdout.paragraphs.any { "never receives holdout observations" in it })
        assertTrue(detail.canVerify)
        assertEquals("supported_not_robust", detail.sections.first { it.title.startsWith("15.") }.badges.first().text)
        assertNotNull(jsonObject(record.record.payload, "relation"))
    }

    @Test
    fun templateCatalogueKeepsRefusalsAndTheM9Boundary() {
        // templates.json: an unedited M14 GET /infinity/templates response.
        val cat = templateCatalogue(fixture<ai.thanos.core.network.TemplateCatalogueDto>("templates.json"))
        assertEquals(9, cat.templates.size)
        val untestable = cat.templates.filterNot { it.testable }
        assertEquals(setOf("game_theory.glosten_milgrom", "game_theory.kyle_lambda"), untestable.map { it.id }.toSet())
        assertTrue(untestable.all { !it.notTestableReason.isNullOrBlank() })
        assertEquals(setOf("physics.ou_volatility", "control.p_feedback"), cat.templates.filter { it.verifiableByM9 }.map { it.id }.toSet())
        assertEquals("game theory", cat.templates.last().discipline)
        assertTrue(cat.templates.all { it.falsification.isNotBlank() && it.mapping.isNotEmpty() })
    }

    @Test
    fun aModelTestFindingShowsItsTemplateAndCannotBeVerified() {
        // record_model_test.json and hypotheses_template.json: unedited responses after one M14 cycle on a
        // synthetic self-exciting series (local test backend). The Omori test came out inconclusive.
        val h = fixture<InfinityHypothesisListDto>("hypotheses_template.json").hypotheses.map(::hypothesisRow).single()
        assertEquals("template", h.kind)
        val record = fixture<RecordDetailDto>("record_model_test.json")
        assertEquals("model_test", record.record.kind)
        val detail = findingDetail(record.record, record.verified, null, null, emptyList(), null, emptyList())
        assertFalse(detail.canVerify)
        val spec = detail.sections.first { it.title.startsWith("4.") }
        assertEquals("physics.omori_aftershocks", spec.facts.first { it.label == "Template" }.value)
        assertEquals("inconclusive", spec.facts.first { it.label == "Template test" }.value)
        assertTrue(spec.facts.any { it.label == "fitted omori_p_train" })
        assertTrue(spec.paragraphs.any { "M9 does not verify model_test records" in it })
        assertTrue(spec.paragraphs.any { "analogy, not a mechanism" in it })
    }

    @Test
    fun failuresBecomePlainProblems() {
        assertEquals(ProblemKind.SignedOut, problemOf(ApiFailure(401, "unauthenticated", "a valid bearer token is required")).kind)
        assertEquals(ProblemKind.Forbidden, problemOf(ApiFailure(403, "forbidden", "research:write")).kind)
        assertEquals(ProblemKind.NotConfigured, problemOf(ApiFailure(503, "infinity_not_configured", "set THANOS_RESEARCH_DATA_PATH")).kind)
        assertEquals(ProblemKind.Conflict, problemOf(ApiFailure(409, "holdout_exhausted", "no budget")).kind)
        assertEquals(ProblemKind.Offline, problemOf(ApiFailure(null, "offline", "x")).kind)
        assertEquals(ProblemKind.Invalid, problemOf(ApiFailure(422, "http_422", "")).kind)
        assertTrue(problemOf(ApiFailure(403, "forbidden", "research:write")).detail.contains("research:write"))
    }
    @Test
    fun theStrategyBookKeepsTheGateTheRefusalReasonAndTheSyntheticSeries() {
        val b = strategyBook(fixture<ai.thanos.core.network.StrategyListDto>("strategies.json"))
        assertEquals(2, b.rows.size)
        val survivor = b.rows[0]
        assertEquals("survivor", survivor.outcome)
        assertTrue(survivor.synthetic) // a synthetic control is never shown as market evidence
        assertEquals(36, survivor.trials)
        assertEquals(2, survivor.survivors.size)
        assertTrue(survivor.reasons.isEmpty())
        val refused = b.rows[1]
        assertEquals("refused", refused.outcome)
        assertTrue(refused.reasons.single().contains("no M9 verification report"))
        assertTrue(b.gate!!.eligible)
        assertEquals("robust_under_stress", b.gate!!.requiredVerdict)
        assertTrue(b.never.any { it.contains("live") })
    }

    @Test
    fun aBlockedGateIsShownAsBlockedAndOffersNoApproval() {
        val book = improvementBook(fixture<ai.thanos.core.network.ImprovementListDto>("improvements.json"))
        assertEquals(listOf("evaluated_blocked", "refused"), book.rows.map { it.state })
        assertEquals(12, book.rows[0].baseCommit.length)
        assertTrue(book.rows[1].reasons.single().contains("protected:security"))
        assertEquals("holdout_registry", book.protectedModules["holdout.py"])
        val d = improvementDetail(fixture<ai.thanos.core.network.ImprovementDetailDto>("improvement_detail.json"))
        val gate = d.gates.single()
        assertEquals("blocked", gate.status)
        assertFalse(gate.ran) // the sandbox never ran: no test result exists
        assertFalse(d.mayApprove)
        assertTrue(d.mayReject)
        assertTrue(d.diff.contains("research/infinity/novelty.py"))
        assertEquals(0, d.blockingFindings)
    }
}
