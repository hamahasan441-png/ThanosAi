package ai.thanos.core.network

import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class IntelligenceApiTest {
    @Test
    fun decodesDashboardSectionsAtoI() {
        // Trimmed from GET /api/v1/intelligence/dashboard after a quick synthetic job.
        val body = """
            {"status":"ok","live_trading":false,
             "A_overview":{"orchestrator":{"dispatching":true,"paused":false,"workers":0,
               "limits":{"max_workers":2},"counts":{"queued":0,"running":0,"completed":1},
               "recovered_after_restart":[],"process_peak_rss_mb":110.7},"datasets":1},
             "B_jobs":{"active":[],"completed":[{"job_id":"3cc6","kind":"manual","status":"completed",
               "stage":"done","progress":1.0,"priority":0,"error":"","requested_by":"api",
               "created_at":1.0,"updated_at":2.0}],"failed":[]},
             "C_universe":[{"dataset_id":"synth_k","version":"44623e","instrument":"SYNTH","timeframe":"H1",
               "rows":2000,"start":1704067200,"end":1711263600,"series":"synthetic","accepted":true}],
             "D_profiles":[{"instrument":"SYNTH","timeframe":"H1","dataset":"synth_k@44623e","series":"synthetic",
               "profile_version":"520a5f","persistence":"no significant persistence","significant_tests":[]}],
             "E_patterns":{"levels":{},"recent":[]},
             "F_hypotheses":{"outcomes":{"requires_more_data":9,"inconclusive":1},
               "recent":[{"hypothesis_id":"hyp_48","statement":"s","instrument":"SYNTH","outcome":"requires_more_data"}]},
             "G_relationships":[{"pair":"AAA/BBB","relationship":"no_relationship_detected","r":null}],
             "H_rankings_note":"research priority, not trading opportunity",
             "I_knowledge":{"negative":0,"reports":[{"report_id":"1a36","kind":"manual_research",
               "subject":"SYNTH:H1:synth_k@44623e","report_hash":"41d2","created_at":1.0}]},
             "evidence_levels":["experimental"],"generated_at":1.0}
        """.trimIndent()
        val d = discoveryJson.decodeFromString(IntelDashboardDto.serializer(), body)
        assertFalse(d.liveTrading)
        assertEquals(1, d.overview.orchestrator.counts["completed"])
        assertEquals("completed", d.jobs.completed.single().status)
        assertEquals("synthetic", d.universe.single().series)
        assertEquals(9, d.hypotheses.outcomes["requires_more_data"])
        assertEquals(null, d.relationships.single().r)
        assertEquals("1a36", d.knowledge.reports.single().reportId)
    }

    @Test
    fun replayNeverShowsRetrospectiveOrFutureAnnotations() {
        val body = """
            {"dataset":"synth_k@44623e","instrument":"SYNTH","timeframe":"H1","series":"synthetic",
             "range":[1000,1003],"bars":{"t":[1707667200,1707670800,1707674400],
               "open":[98.0,98.1,98.0],"high":[98.3,98.2,98.2],"low":[98.0,97.9,97.6],"close":[98.1,98.0,97.8]},
             "annotations":[
               {"annotation_id":"a1","kind":"confirmed_later","ref":"e1","label":"breakout_bear","family":"structure",
                "time":1707674400,"index":1002,"visible_from":1707688800,"price":97.9,"direction":-1,
                "status":"confirmed","algorithm":"structure.breakout_bear@9.1"},
               {"annotation_id":"a2","kind":"known_at_time","ref":"e2","label":"liquidity_sweep","family":"liquidity",
                "time":1707670800,"index":1001,"visible_from":1707674400,"price":98.05,"direction":1,"status":"confirmed"},
               {"annotation_id":"a3","kind":"retrospective","ref":"e2","label":"+10 bars","family":"outcome",
                "time":1707670800,"index":1001,"visible_from":1707674400,"price":98.05,"direction":0,"status":"measured"}],
             "events_hash":"abc","problems":[]}
        """.trimIndent()
        val chart = discoveryJson.decodeFromString(IntelChartDto.serializer(), body)
        assertEquals(3, chart.bars.close.size)
        val shown = visibleAt(chart.annotations, 1707678000)
        assertEquals(listOf("a2"), shown.map { it.annotationId })
        assertTrue(visibleAt(chart.annotations, 1707688800).none { it.kind == "retrospective" })
        assertTrue(chart.annotations.all { it.kind in AnnotationKinds })
    }

    @Test
    fun rankingsAndReportFlattenToPlainLines() {
        val rankings = discoveryJson.parseToJsonElement(
            """
            {"instruments_to_research":{"criteria":"weighted criteria listed per item",
               "disclaimer":"research priority, not a trading opportunity",
               "items":[{"instrument":"SYNTH","score":0.2884,"criteria":[]}]},
             "dead_ends":{"criteria":"negative knowledge","disclaimer":"research priority, not a trading opportunity",
               "items":[{"hypothesis":"h","score":0.0,"why":"rejected; do not retest"}]}}
            """.trimIndent(),
        ) as JsonObject
        val views = rankingViews(rankings)
        assertEquals(2, views.size)
        assertEquals("0.2884  SYNTH", views[0].lines.single())
        assertTrue(views.all { it.disclaimer.contains("not a trading opportunity") })
        assertTrue(views[1].lines.single().endsWith("| rejected; do not retest"))

        val report = discoveryJson.decodeFromString(
            IntelReportDto.serializer(),
            """{"report_id":"r","subject":"SYNTH:H1:x","report_hash":"h",
                "sections":[{"key":"executive_summary","title":"Executive summary",
                  "content":{"series":"synthetic","synthetic_warning":"synthetic test data"}},
                  {"key":"negative_knowledge","title":"Negative knowledge","content":[]}]}""",
        )
        val lines = reportLines(report)
        assertEquals("1. Executive summary", lines[0].first)
        assertTrue(lines[0].second.contains("synthetic_warning: synthetic test data"))
        assertEquals("0 records", lines[1].second)
    }
}
