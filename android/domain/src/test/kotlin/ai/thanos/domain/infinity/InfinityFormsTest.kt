package ai.thanos.domain.infinity

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class InfinityFormsTest {
    private fun errors(f: CycleForm) = validateCycle(f).second

    @Test
    fun cycleRulesMatchTheBackend() {
        // CycleIn bounds and InfinityRuntime.check_cross, one rule per case.
        assertTrue(errors(CycleForm()).any { "at least one dataset" in it })
        assertTrue(errors(CycleForm(datasets = (1..7).map { "d$it@1" })).any { "at most 6" in it })
        assertTrue(errors(CycleForm(datasets = listOf("a@1"), maxQuestions = "13")).any { "1 to 12" in it })
        assertTrue(errors(CycleForm(datasets = listOf("a@1"), seed = "-1")).any { "Seed" in it })
        assertTrue(errors(CycleForm(datasets = listOf("a@1"), crossSources = listOf("b@1"))).any { "need the cross_asset" in it })
        assertTrue(errors(CycleForm(datasets = listOf("a@1"), kinds = listOf("cross_asset"))).any { "at least one cross source" in it })
        assertTrue(errors(CycleForm(datasets = listOf("a@1"), kinds = listOf("cross_asset"), crossSources = listOf("a@1")))
            .any { "another dataset" in it })
        assertTrue(errors(CycleForm(datasets = listOf("a@1"), kinds = listOf("astrology"))).any { "Unknown" in it })
        val (ok, none) = validateCycle(
            CycleForm(datasets = listOf("a@1"), kinds = listOf("cross_asset", "regime"), crossSources = listOf("b@1"), maxQuestions = " 6 ", seed = "7"),
        )
        assertTrue(none.isEmpty())
        assertEquals(CycleRequest(listOf("a@1"), 6, 7, listOf("cross_asset", "regime"), listOf("b@1")), ok)
    }

    @Test
    fun parallelJobsNeedIsolatedProcesses() {
        // M13: CycleIn.parallelism 1..32; InfinityRuntime.check_compute refuses parallel in-process runs.
        val base = CycleForm(datasets = listOf("a@1"))
        assertTrue(errors(base.copy(parallelism = "2")).any { "needs isolated processes" in it })
        assertTrue(errors(base.copy(isolated = true, parallelism = "0")).any { "1 to 32" in it })
        assertTrue(errors(base.copy(isolated = true, parallelism = "x")).any { "1 to 32" in it })
        val r = validateCycle(base.copy(isolated = true, parallelism = " 3 ")).first!!
        assertEquals(3, r.parallelism)
        assertEquals("process", r.isolation)
        val serial = validateCycle(base).first!!
        assertEquals(1, serial.parallelism)
        assertEquals("none", serial.isolation)
    }

    @Test
    fun templatesNeedTheTemplateKindAndAreListedOnce() {
        // M14: CycleIn.templates (max 9, no repeats) and InfinityRuntime.check_templates.
        val base = CycleForm(datasets = listOf("a@1"))
        assertTrue(errors(base.copy(templates = listOf("control.p_feedback"))).any { "template question kind" in it })
        assertTrue(errors(base.copy(kinds = listOf("template"), templates = listOf("x", "x"))).any { "at most once" in it })
        val all = validateCycle(base.copy(kinds = listOf("template"))).first!!
        assertNull(all.templates) // the backend offers every template the data can test
        val one = validateCycle(base.copy(kinds = listOf("template"), templates = listOf("game_theory.focal_points"))).first!!
        assertEquals(listOf("game_theory.focal_points"), one.templates)
        assertTrue("template" in InfinityVocabulary.questionKinds)
    }

    @Test
    fun verifyRulesMatchVerifyConfigIn() {
        assertNotNull(validateVerify("kr_1", VerifyForm()).first)
        assertTrue(validateVerify("kr_1", VerifyForm(alpha = "0.2")).second.any { "Alpha" in it })
        assertTrue(validateVerify("kr_1", VerifyForm(permutations = "10")).second.any { "Permutations" in it })
        assertTrue(validateVerify("kr_1", VerifyForm(maxRows = "100")).second.any { "Max rows" in it })
        assertTrue(validateVerify("kr_1", VerifyForm(dataset = "nover")).second.any { "dataset_id@version" in it })
        val r = validateVerify("kr_1", VerifyForm(holdoutId = " kr_h ")).first!!
        assertEquals("kr_h", r.holdoutId)
        assertNull(r.maxRows)
    }

    @Test
    fun emeraldIsOnlyForVerifiedEvidence() {
        val verified = V.verdictMeaning.keys.filter { V.verdict(it).tone == Tone.Verified }
        assertEquals(listOf("robust_under_stress"), verified)
        listOf("rejected", "rejected_directional").forEach { assertEquals(Tone.Failure, V.verdict(it).tone) }
        listOf("supported_not_robust", "fragile", "inconclusive").forEach { assertEquals(Tone.Uncertain, V.verdict(it).tone) }
        assertEquals(Tone.Verified, V.grade("robust_under_adversarial_testing").tone)
        assertEquals(Tone.Info, V.grade("out_of_sample_validated").tone)
        // Request success is health, not evidence: health never uses the verified colour.
        HealthState.entries.forEach { assertTrue(V.healthTone(it) != Tone.Verified) }
    }

    @Test
    fun stagesAndRunsMapFromBackendStates() {
        assertEquals(StageStatus.Pending, V.stage(false, null))
        assertEquals(StageStatus.NotApplicable, V.stage(true, null))
        assertEquals(StageStatus.Failed, V.stage(true, false))
        assertTrue(V.canPause("running") && !V.canPause("paused") && V.canResume("paused"))
        assertTrue(!V.canCancel("completed") && V.canCancel("queued"))
        assertEquals(HealthState.Failed, V.runState("timed_out"))
        assertEquals("2024-07-01 00:00 UTC", formatUtc(1719792000.0))
        assertEquals("—", formatUtc(null))
    }

    private companion object {
        val V = InfinityVocabulary
    }
}
