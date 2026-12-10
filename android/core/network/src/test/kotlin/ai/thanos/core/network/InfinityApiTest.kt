package ai.thanos.core.network

import java.io.IOException
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import retrofit2.HttpException
import retrofit2.Response
import retrofit2.http.DELETE
import retrofit2.http.GET
import retrofit2.http.PATCH
import retrofit2.http.POST
import retrofit2.http.PUT

// The bodies in src/test/resources/infinity are trimmed copies of real
// /api/v1/infinity responses: a copy of the M10 real-data store (BTCUSDT and
// ETHUSDT H1, CP-022) served by the backend with read-only GET requests. Lists
// were shortened; no value was edited.
class InfinityApiTest {
    private fun body(name: String): String =
        requireNotNull(javaClass.classLoader.getResource("infinity/$name")) { name }.readText()

    @Test
    fun decodesStatusWithGraphSummary() {
        val s = infinityJson.decodeFromString<InfinityStatusDto>(body("status.json"))
        assertTrue(s.configured)
        assertEquals(listOf("information_scan", "sparse_regression", "genetic_programming"), s.methods.keys.toList())
        assertEquals(1860, s.graph?.records)
        assertEquals(20, s.graph?.byKind?.get("verification_report"))
        assertTrue("robust_under_stress" in s.neverAssignedByACycle)
        assertEquals(20000, s.maxRows)
    }

    @Test
    fun decodesCyclesWithDerivedFeaturesAndClockCheck() {
        val cycles = infinityJson.decodeFromString<CycleListDto>(body("cycles.json")).cycles
        assertEquals(2, cycles.size)
        val c = cycles[0]
        assertEquals("binance_ethusdt_h1@d7ed9c6d23c83405187d", c.dataset)
        val clock = c.derivedFeatures!!.clock.values.single()
        assertEquals(0, clock.strongestLag)
        assertEquals(0.8375512329036967, clock.correlationByLag.getValue("0"), 1e-12)
        assertFalse(clock.flagged)
        assertEquals(1719792000L, c.holdoutCuts.values.first())
        assertEquals(12, c.negativeControls.tested)
        assertTrue(cycles[1].results.isNotEmpty())
    }

    @Test
    fun decodesQuestionsAndHypotheses() {
        val q = infinityJson.decodeFromString<QuestionListDto>(body("questions.json")).questions.first()
        assertEquals("cross_asset", q.kind)
        assertEquals(0.99, q.priority.factors.getValue("similarity_to_past"), 0.0)
        val h = infinityJson.decodeFromString<InfinityHypothesisListDto>(body("hypotheses.json")).hypotheses.first()
        assertEquals("inconclusive", h.validation.status)
        assertEquals(1e-6, h.validation.primaryP!!, 0.0)
        assertEquals("cross_asset", jsonString(h.specification, "kind"))
        assertEquals(2, h.evidenceLevel.level)
        assertTrue(h.nullHypothesis.contains("no information"))
    }

    @Test
    fun decodesVerificationDetailWithEvidence() {
        val v = infinityJson.decodeFromString<VerificationDetailDto>(body("verification.json"))
        assertTrue(v.progress.done)
        assertEquals(listOf("integrity", "leakage", "sign", "sensitivity", "purged_cv", "reliability", "adversarial", "holdout"),
            v.progress.stages.map { it.stage })
        val p = v.report!!.payload
        assertEquals("supported_not_robust", p.verdict)
        assertEquals(listOf("reliability not passed"), p.reasons)
        assertNull(p.stages.getValue("sign").passed) // magnitude only: no direction to test
        val rel = p.evidence.statistics.reliability!!
        assertEquals(false, rel.sample!!.adequate)
        assertEquals(923.0, rel.sample!!.effectiveRows!!, 0.0)
        assertEquals(5, rel.foldStability!!.values.size)
        assertTrue(rel.effect!!.lo!! < rel.effect!!.estimate!! && rel.effect!!.estimate!! < rel.effect!!.hi!!)
        assertEquals("stable", p.evidence.sensitivity!!.classification)
        assertEquals("repeat_served_from_record", p.evidence.holdout!!.status)
        assertNotNull(p.evidence.adversarial!!.regimeSpecific)
        assertEquals("reproduced", p.evidence.replication.single().status)
        assertEquals("regime.vol", jsonString(jsonObject(p.evidence.finding, "condition"), "feature"))
        assertNull(v.execution)
    }

    @Test
    fun decodesHoldoutsAndDropsAnyObservationField() {
        val list = infinityJson.decodeFromString<HoldoutListDto>(body("holdouts.json")).holdouts
        val h = list.first()
        assertEquals("active", h.status)
        assertEquals(12, h.payload.budget)
        assertEquals(3, h.budgetLeft)
        assertEquals(9, h.distinctConfigurations)
        assertEquals(4416, h.payload.holdoutRows)
        // Even if a future or compromised backend added observations, the client
        // has no field to hold them and re-encodes none.
        val injected = """{"record_id":"kr_x","status":"active","bars":[[1,2,3]],"close":[1.0],
            "payload":{"budget":3,"holdout_start":5,"close":[9.9],"bars":{"t":[1]}}}"""
        val decoded = infinityJson.decodeFromString<HoldoutDto>(injected)
        val again = infinityJson.encodeToString(decoded)
        assertFalse(again.contains("bars") || again.contains("close"))
        val forbidden = setOf("bars", "close", "open", "high", "low", "observations", "prices", "values")
        listOf(HoldoutDto::class.java, HoldoutPayloadDto::class.java, HoldoutAccessDto::class.java).forEach { cls ->
            cls.declaredFields.forEach { f -> assertFalse("${cls.simpleName}.${f.name}", f.name in forbidden) }
        }
    }

    @Test
    fun decodesGraphContradictionsSearchMetaAndCalibration() {
        val r = infinityJson.decodeFromString<RecordDetailDto>(body("record.json"))
        assertTrue(r.verified)
        assertEquals("information_relation", r.record.kind)
        assertEquals(r.record.recordId, r.neighbourhood.root)
        assertEquals(0, r.neighbourhood.nodes.first().distance)
        assertTrue(r.neighbourhood.edges.isNotEmpty())
        val c = infinityJson.decodeFromString<ContradictionListDto>(body("contradictions.json")).contradictions.first()
        assertEquals("open", c.resolution)
        assertEquals("supported", c.earlier.claim.conclusion)
        assertEquals("rejected", c.later.claim.conclusion)
        val s = infinityJson.decodeFromString<SearchListDto>(body("search.json")).results
        assertTrue(s.all { it.similarity > 0 })
        val m = infinityJson.decodeFromString<MetaPerformanceDto>(body("meta.json"))
        assertEquals(2, m.methods.getValue("information_scan").reproductionRate90.size)
        assertEquals(20, m.verification.verificationsConsidered)
        // Trimmed from the M10 calibration at 3,000 rows (CP-022), one scenario kept.
        val cal = """{"calibrations":[{"report_id":"kr_77f3790779fe4ec1babdf9236cdb6","created_at":1796881885.14,
            "run_id":"cal_m10_3000","passed":false,"config":{"n":3000,"seeds":10},
            "scenarios":[{"checks":{"cross_direction_false_positive":{"count":0,"passed":true,"rate":0.0}},
            "passed":true,"record_id":"kr_70840c04249e4d23ae22328679ee0","scenario":"xa_independent","seconds":2.03}]}]}"""
        val report = infinityJson.decodeFromString<CalibrationListDto>(cal).calibrations.single()
        assertEquals(false, report.passed)
        assertEquals("xa_independent", report.scenarios.single().scenario)
    }

    @Test
    fun cycleRequestCarriesOnlyCycleInFields() {
        val defaults = infinityJson.encodeToString(
            CycleRequestBody(listOf("a@1"), maxQuestions = 4, seed = 0, kinds = null, crossSources = emptyList()),
        )
        assertEquals(
            """{"datasets":["a@1"],"max_questions":4,"seed":0,"cross_sources":[],"parallelism":1,"isolation":"none"}""",
            defaults,
        )
        val cross = infinityJson.encodeToString(
            CycleRequestBody(listOf("a@1"), 6, 7, listOf("cross_asset"), listOf("b@2"), parallelism = 2, isolation = "process"),
        )
        val keys = infinityJson.parseToJsonElement(cross).jsonObject.keys
        assertEquals(setOf("datasets", "max_questions", "seed", "kinds", "cross_sources", "parallelism", "isolation"), keys)
        val verify = infinityJson.encodeToString(VerificationRequestBody("kr_1", VerifyConfigBody(holdoutId = "kr_h")))
        val cfg = infinityJson.parseToJsonElement(verify).jsonObject.getValue("config").jsonObject
        assertEquals(setOf("alpha", "permutations", "cv_folds", "cv_permutations", "window", "seed", "holdout_id"), cfg.keys)
    }

    @Test
    fun failuresKeepTheBackendCodeAndNothingElse() {
        val forbidden = HttpException(
            Response.error<Any>(
                403,
                """{"error":{"code":"forbidden","message":"research:write is required","request_id":"r1"}}"""
                    .toResponseBody("application/json".toMediaType()),
            ),
        )
        assertEquals(ApiFailure(403, "forbidden", "research:write is required"), apiFailure(forbidden))
        val unprocessable = HttpException(
            Response.error<Any>(422, """{"detail":[{"msg":"bad"}]}""".toResponseBody("application/json".toMediaType())),
        )
        assertEquals("http_422", apiFailure(unprocessable).code)
        assertTrue(apiFailure(IOException("reset")).offline)
    }

    @Test
    fun decodesComputeStatusFromTheBackend() {
        // compute.json: an unedited M13 response after one isolated cycle with parallelism 2
        // (synthetic dataset, local test backend).
        val c = infinityJson.decodeFromString<ComputeDto>(body("compute.json"))
        assertFalse(c.host.gpu.supported)
        assertNull(c.host.gpu.detected)
        assertTrue(c.isolation.available)
        assertTrue("not a sandbox" in c.isolation.boundary)
        assertEquals(2, c.pool.maxParallel)
        assertEquals(1024, c.jobLimits.memoryMb)
        assertEquals(listOf("infinity.experiment"), c.registeredJobs)
        assertEquals(70.0, c.usage?.chargedCpuSeconds24h ?: 0.0, 0.0)
        val run = c.recentCycles.single().compute
        assertNotNull(run)
        assertEquals("isolated_processes", run!!.mode)
        assertEquals(run.jobs, run.succeeded)
        assertTrue(run.failed.isEmpty())
        assertFalse(run.incomplete)
    }

    @Test
    fun decodesImprovementProposalsTheBlockedGateAndTheRefusals() {
        // improvements.json, improvement_detail.json, improvement_evaluate.json, improvement_refused.json and
        // improvement_decision_refused.json: unedited M16 responses from the local enforced test backend. The
        // container had no reachable Docker daemon, so the gate is blocked, as it must be.
        val list = infinityJson.decodeFromString<ImprovementListDto>(body("improvements.json"))
        assertTrue(list.sourceConfigured)
        val (proposed, refused) = list.proposals
        assertEquals("evaluated_blocked", proposed.state)
        assertEquals(listOf("research/infinity/novelty.py"), proposed.paths)
        assertEquals("refused", refused.state)
        assertEquals(listOf("backend/app/security/rbac.py: protected:security"), refused.reasons)
        assertEquals("m9_gate", list.policy.protectedModules["verification.py"])
        assertTrue("apply a patch" in list.policy.never)
        val detail = infinityJson.decodeFromString<ImprovementDetailDto>(body("improvement_detail.json"))
        assertEquals("evaluated_blocked", detail.state)
        assertTrue(detail.verified)
        assertNull(detail.decision)
        assertTrue(detail.proposal.payload.diff.contains("+    return x + 1  # same value"))
        val gate = detail.evaluations.single().payload
        assertEquals("blocked", gate.status)
        assertEquals("not_run", gate.gate)
        assertTrue(gate.reasons.single().startsWith("sandbox unavailable"))
        val started = infinityJson.decodeFromString<StartedDto>(body("improvement_evaluate.json"))
        assertEquals("queued", started.status)
        assertTrue(started.created)
        val refusal = apiFailure(HttpException(Response.error<Any>(400,
            body("improvement_refused.json").toResponseBody("application/json".toMediaType()))))
        assertEquals("proposal_refused", refusal.code)
        val notPassed = apiFailure(HttpException(Response.error<Any>(409,
            body("improvement_decision_refused.json").toResponseBody("application/json".toMediaType()))))
        assertEquals("gate_not_passed", notPassed.code)
        assertTrue("blocked" in notPassed.message)
        val req = infinityJson.parseToJsonElement(
            infinityJson.encodeToString(ImprovementDecisionBody("reject", "not needed"))).jsonObject
        assertEquals("reject", req.getValue("decision").jsonPrimitive.content)
    }

    @Test
    fun decodesStrategyDnaRecordsTheGateAndTheRefusal() {
        // strategies.json, strategy_started.json, strategy_refused.json: unedited M15 responses from the
        // local test backend (synthetic P-feedback data; enforced app, researcher and observer tokens).
        val list = infinityJson.decodeFromString<StrategyListDto>(body("strategies.json"))
        assertEquals("robust_under_stress", list.requiredVerdict)
        assertTrue(list.researchStore)
        assertTrue("live trading" in list.never)
        assertEquals("(human) paper_candidate", list.ladder.last())
        val gate = list.gate!!
        assertTrue(gate.eligible)
        assertEquals("next_ret", gate.target)
        assertEquals(true, gate.holdoutPassed)
        val (survivor, refused) = list.strategies
        assertEquals("survivor", survivor.outcome)
        assertEquals(36, survivor.trials)
        assertEquals(2, survivor.survivors.size)
        assertEquals("experimental", survivor.evidenceGrade)
        assertEquals("synthetic", survivor.series)
        assertEquals("refused", refused.outcome)
        assertNull(refused.reportId)
        assertEquals(listOf("no M9 verification report: verify the finding first"), refused.reasons)
        val started = infinityJson.decodeFromString<StartedDto>(body("strategy_started.json"))
        assertEquals("queued", started.status)
        assertTrue(started.runId!!.startsWith("sd_"))
        val failure = apiFailure(HttpException(Response.error<Any>(400,
            body("strategy_refused.json").toResponseBody("application/json".toMediaType()))))
        assertEquals("invention_refused", failure.code)
        assertTrue("verify the finding first" in failure.message)
        val req = infinityJson.parseToJsonElement(infinityJson.encodeToString(InventRequestBody("kr_1"))).jsonObject
        assertEquals("kr_1", req.getValue("record_id").jsonPrimitive.content)
        assertEquals("5.0", req.getValue("config").jsonObject.getValue("cost_bps").jsonPrimitive.content)
    }

    @Test
    fun decodesTheTemplateCatalogueFromTheBackend() {
        // templates.json: an unedited M14 GET /infinity/templates response (local test backend).
        val c = infinityJson.decodeFromString<TemplateCatalogueDto>(body("templates.json"))
        assertEquals("infinity-templates-1", c.version)
        assertEquals(9, c.templates.size)
        assertEquals(setOf("physics", "control", "game_theory"), c.templates.map { it.discipline }.toSet())
        val kyle = c.templates.single { it.id == "game_theory.kyle_lambda" }
        assertFalse(kyle.testableOnStoredOhlcv)
        assertTrue("signed order flow" in kyle.notTestableReason!!)
        val ou = c.templates.single { it.id == "physics.ou_volatility" }
        assertTrue(ou.verifiableByM9 && ou.testableOnStoredOhlcv)
        assertNull(ou.notTestableReason)
        assertEquals(listOf("high", "low", "close"), ou.requiredData)
        assertEquals(setOf("physics.ou_volatility", "control.p_feedback"), c.templates.filter { it.verifiableByM9 }.map { it.id }.toSet())
        val chosen = infinityJson.encodeToString(
            CycleRequestBody(listOf("a@1"), 4, 0, listOf("template"), emptyList(), templates = listOf("control.p_feedback")),
        )
        assertEquals(listOf("control.p_feedback"),
            infinityJson.parseToJsonElement(chosen).jsonObject.getValue("templates").jsonArray.map { it.jsonPrimitive.content })
    }

    @Test
    fun everyRetrofitPathIsRelativeToTheVersionedBaseUrl() {
        // BuildConfig.API_BASE_URL already ends in /api/v1/. A path that repeats
        // the prefix (or starts with "/") reaches a route that does not exist.
        val apis = listOf(
            AgentsApi::class.java, AiCatalogApi::class.java, AmqiApi::class.java, DiscoveryApi::class.java,
            EngineeringApi::class.java, HealthApi::class.java, InfinityApi::class.java, IntelligenceApi::class.java,
            MemoryApi::class.java, QuantApi::class.java, ResearchApi::class.java, SecurityApi::class.java,
            TradingApi::class.java, WorkflowApi::class.java,
        )
        var checked = 0
        apis.forEach { api ->
            api.declaredMethods.forEach { m ->
                val path = m.getAnnotation(GET::class.java)?.value ?: m.getAnnotation(POST::class.java)?.value
                    ?: m.getAnnotation(PUT::class.java)?.value ?: m.getAnnotation(DELETE::class.java)?.value
                    ?: m.getAnnotation(PATCH::class.java)?.value ?: return@forEach
                assertFalse("${api.simpleName}.${m.name}: $path", path.startsWith("api/") || path.startsWith("/"))
                checked++
            }
        }
        assertTrue(checked > 100)
    }

    @Test
    fun numbersAreReadableAcrossMagnitudes() {
        assertEquals("1.00e-06", formatNumber(1e-6))
        assertEquals("0.0199", formatNumber(0.019865294029224767))
        assertEquals("2.386", formatNumber(2.385811))
        assertEquals("13127", formatNumber(13127.0))
        assertEquals("0", formatNumber(0.0))
    }
}
