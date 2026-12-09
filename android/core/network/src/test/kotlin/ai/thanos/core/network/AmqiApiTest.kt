package ai.thanos.core.network

import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

// Bodies are trimmed copies of /api/v1/amqi responses from a backend run on a
// synthetic random walk (Phase 12 checkpoint).
class AmqiApiTest {
    @Test
    fun statusSaysResearchNeedsNoProvider() {
        val body = """
            {"status":"configured","version":"12.0","execution":"phase10_worker",
             "policy":{"mode":"full_offline","core_requires_provider":false,"llm_allowed_to":["narrate","interpret",
             "document","describe"],"narration_enabled":false,"selected_provider":null,"selected_model":null,"notes":[]},
             "studies":["anomalies","calibration","causal"],"limits":{"max_active_programs":2,
             "max_studies_per_program":20,"batch_seconds":40.0,"max_bars_per_dataset":200000},"active_programs":0,
             "library":{"genome":{"not_graded":1},"motif":{"requires_more_data":12}},
             "latest_calibration":{"record_id":"kr_67485a267a5a458e89a1c3471a92f","passed":true,"created_at":1796819317.1}}
        """.trimIndent()
        val dto = discoveryJson.decodeFromString(AmqiStatusDto.serializer(), body)
        val lines = amqiStatusLines(dto)
        assertTrue(lines[1].endsWith("needs a model provider: no"))
        assertTrue(lines[2].startsWith("Narration off"))
        assertTrue(lines.contains("Latest null calibration: passed"))
        assertTrue(lines.contains("motif: requires_more_data 12"))
        val off = discoveryJson.decodeFromString(
            AmqiStatusDto.serializer(),
            """{"status":"not_configured","reason":"THANOS_RESEARCH_DATA_PATH is not set",
               "policy":{"mode":"full_offline","core_requires_provider":false}}""",
        )
        assertEquals("AMQI X not_configured: THANOS_RESEARCH_DATA_PATH is not set", amqiStatusLines(off)[0])
    }

    @Test
    fun opportunitiesAndRecommendations() {
        val body = """
            {"opportunities":[{"opportunity_id":"65205a86a312b722","study":"mtf","dataset":"syn_a@4e1130823d69aa7adc4d",
             "instrument":"AAA","timeframe":"H1","series":"synthetic","rows":2500,"priority":0.8392,
             "scores":{"novelty":1.0,"cost":0.0083},"estimated_seconds":0.5,"feasible":true,"needs_more_data":false,
             "reasons":[]},
             {"opportunity_id":"x","study":"evolution","dataset":"d@v","instrument":"BBB","timeframe":"H1",
             "priority":0.2,"feasible":false,"needs_more_data":true,"estimated_seconds":1.0,
             "reasons":["needs 2000 bars, has 900"]}],
             "total":9,"data_recommendations":[{"dataset":"d@v","instrument":"BBB","timeframe":"H1",
             "bars_available":900,"bars_needed":2000,"action":"import more history through the data acquisition endpoints"}]}
        """.trimIndent()
        val dto = discoveryJson.decodeFromString(AmqiOpportunityListDto.serializer(), body)
        assertEquals("mtf on AAA H1 priority 0.839 ~0 s", opportunityLine(dto.opportunities[0]))
        assertTrue(opportunityLine(dto.opportunities[1]).contains("[not feasible] - needs 2000 bars"))
        assertTrue(recommendationLine(dto.dataRecommendations[0]).startsWith("d@v: 900 of 2000 bars"))
    }

    @Test
    fun programsShowProgressResultsAndAllowedActions() {
        val body = """
            {"programs":[{"program_id":"ap_adb4d0002f5e4fa4b9e65735031e3","name":"dump","status":"completed",
             "plan":[{"opportunity_id":"calibration","study":"calibration","dataset":null},
                     {"opportunity_id":"2b580c5ac4f85301","study":"motifs","dataset":"syn_a@4e1130823d69aa7adc4d"}],
             "cursor":2,"results":{"2b580c5ac4f85301":{"dataset":"syn_a@4e1130823d69aa7adc4d",
             "grades":{"requires_more_data":12},"new":12,"records":12,"seconds":0.47,"status":"done","study":"motifs"},
             "calibration":{"dataset":null,"grades":{"not_graded":1},"new":1,"records":1,"status":"done",
             "study":"calibration"}},"pause_requested":false,"cancel_requested":false,
             "workflow_run_id":"wfx_390c532a747a4b8e86ff5cf4"}]}
        """.trimIndent()
        val p = discoveryJson.decodeFromString(AmqiProgramListDto.serializer(), body).programs[0]
        assertEquals("dump completed 2/2 studies", programLine(p))
        assertTrue(programActions(p).isEmpty())
        assertTrue(programResultLines(p).contains("motifs on syn_a@4e1130823d69aa7adc4d: 12 records (12 new) requires_more_data 12"))
        assertEquals(listOf("pause", "cancel"), programActions(p.copy(status = "running")))
        assertTrue(programActions(p.copy(status = "running", cancelRequested = true)).isEmpty())
        assertEquals(listOf("resume", "cancel"), programActions(p.copy(status = "paused")))
        val failed = p.copy(results = mapOf("x" to AmqiStudyResultDto(status = "failed", study = "grammar", error = "boom")))
        assertEquals("grammar on synthetic: FAILED boom", programResultLines(failed)[0])
    }

    @Test
    fun recordDetailMarksSyntheticAndWeakEvidence() {
        val body = """
            {"record_id":"kr_bf7663ac6cfe47bcbab3f7297f6b0","kind":"motif","created_at":1796819317.6,
             "source":"motifs","dataset":"syn_a@4e1130823d69aa7adc4d","instrument":"AAA","timeframe":"H1",
             "series":"synthetic","code_version":"a2f46e8041cb","evidence_grade":"requires_more_data",
             "confidence":{"n_train":12,"q":0.7010253465228158,"ci95":[-0.67,1.23]},
             "limitations":["historical bars only; no order flow, no fundamentals, no calendar data"],
             "title":"AAA H1 48-bar motif (23 occurrences)","verified":true,"lineage":{"parents":[],"children":[]}}
        """.trimIndent()
        val r = discoveryJson.decodeFromString(AmqiRecordDto.serializer(), body)
        val lines = recordDetailLines(r)
        assertEquals("motif [requires_more_data] SYNTHETIC AAA H1 48-bar motif (23 occurrences)", lines[0])
        assertTrue(lines.contains("Record hash verified"))
        assertTrue(lines.contains("Synthetic series: calibration only, never market evidence"))
        assertTrue(lines.contains("n_train: 12"))
        assertTrue(lines.last().startsWith("Limitation: "))
        assertTrue(gradeIsWeak(r.evidenceGrade))
        assertFalse(gradeIsWeak("out_of_sample_validated"))
    }

    @Test
    fun calibrationLine() {
        val body = """
            {"calibrations":[{"record_id":"kr_67485a267a5a458e89a1c3471a92f","created_at":1796819317.1,
             "code_version":"a2f46e8041cb","passed":true,"tests":992,"false_out_of_sample_validated":0,
             "statistically_supported_share":0.0,"positive_control":{"detected":true}}],
             "how_to_run":"POST /amqi/programs with calibrate=true"}
        """.trimIndent()
        val c = discoveryJson.decodeFromString(AmqiCalibrationListDto.serializer(), body).calibrations[0]
        assertEquals(
            "Calibration passed: 992 null tests, 0 false out-of-sample findings, supported share 0.000",
            calibrationLine(c),
        )
    }

    @Test(expected = IllegalArgumentException::class)
    fun unknownProgramActionIsRefusedLocally() {
        val api = object : AmqiApi {
            override suspend fun status() = AmqiStatusDto()
            override suspend fun opportunities(limit: Int) = AmqiOpportunityListDto()
            override suspend fun programs(limit: Int) = AmqiProgramListDto()
            override suspend fun createProgram(body: AmqiProgramRequestDto) = AmqiProgramCreatedDto()
            override suspend fun programControl(programId: String, action: String) = AmqiProgramDto()
            override suspend fun knowledge(kind: String?, limit: Int) = AmqiKnowledgeDto()
            override suspend fun record(recordId: String) = AmqiRecordDto()
            override suspend fun calibration(limit: Int) = AmqiCalibrationListDto()
        }
        runBlocking { api.controlProgram("ap_1", "promote") }
    }
}
