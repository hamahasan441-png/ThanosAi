package ai.thanos.data.infinity

import ai.thanos.core.network.ContradictionDto
import ai.thanos.core.network.RecordDto
import ai.thanos.core.network.VerificationDetailDto
import ai.thanos.core.network.VerificationReportDto
import ai.thanos.core.network.formatNumber
import ai.thanos.core.network.jsonBool
import ai.thanos.core.network.jsonDouble
import ai.thanos.core.network.jsonObject
import ai.thanos.core.network.jsonString
import ai.thanos.core.network.jsonText
import ai.thanos.domain.infinity.Badge
import ai.thanos.domain.infinity.ChartSpec
import ai.thanos.domain.infinity.DetailSection
import ai.thanos.domain.infinity.Fact
import ai.thanos.domain.infinity.FindingDetail
import ai.thanos.domain.infinity.InfinityVocabulary as V
import ai.thanos.domain.infinity.StageCell
import ai.thanos.domain.infinity.Target
import ai.thanos.domain.infinity.Tone
import ai.thanos.domain.infinity.VerificationRow
import ai.thanos.domain.infinity.formatUtc
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.doubleOrNull

private fun n(v: Double?) = v?.let(::formatNumber) ?: "—"
private fun yesNo(v: Boolean?) = when (v) { true -> "yes"; false -> "no"; null -> "not applicable" }
private fun utc(v: Long?) = formatUtc(v?.toDouble())

/** Sections drawn from one verification report (also used inside the finding detail). */
fun reportSections(rep: VerificationReportDto, verified: Boolean?): List<DetailSection> {
    val p = rep.payload
    val e = p.evidence
    val rel = e.statistics.reliability
    val out = mutableListOf<DetailSection>()

    out += DetailSection(
        title = "Verdict and why",
        badges = listOf(V.verdict(p.verdict), V.grade(rep.evidenceGrade)) + p.classifications.map(V::classification),
        paragraphs = listOfNotNull(V.verdictMeaning[p.verdict]) + p.reasons.map { "Reason: $it" } +
            listOf("Never assigned here: ${p.neverAssigned.joinToString().ifEmpty { "—" }}.", p.trading).filter { it.isNotBlank() },
    )

    val template = p.method == "template"
    if (template) out += templateTestSection(p.stages, e)

    val effect = rel?.effect
    if (!template) out += DetailSection(
        title = "Effect, intervals and FDR",
        facts = listOfNotNull(
            effect?.let { Fact("Effect (${it.measure})", "${n(it.estimate)} [${n(it.lo)}, ${n(it.hi)}], null level ${n(it.nullLevel)}") },
            effect?.let { Fact("Interval method", "${it.method}${it.nBoot?.let { b -> ", $b resamples" } ?: ""}") },
            Fact("Interval above the null", yesNo(rel?.effectCiAboveNull)),
            rel?.fdr?.let { Fact("FDR family", "${it.tests ?: "—"} tests, ${it.discoveries ?: "—"} discoveries; " +
                "expected false discoveries at most ${n(it.expectedFalseDiscoveriesAtMost)} (${it.method})") },
        ),
        charts = listOfNotNull(
            effect?.let { ef ->
                if (ef.estimate != null && ef.lo != null && ef.hi != null) {
                    ChartSpec.Interval("Effect with its interval and the null level", ef.estimate!!, ef.lo!!, ef.hi!!, ef.nullLevel, "nats")
                } else null
            },
        ),
    )

    if (!template) out += DetailSection(
        title = "Reliability",
        badges = listOf(Badge("reliability ${if (rel?.passed == true) "passed" else if (rel?.passed == false) "not passed" else "not run"}",
            if (rel?.passed == true) Tone.Verified else if (rel?.passed == false) Tone.Failure else Tone.Neutral)),
        facts = listOfNotNull(
            rel?.sample?.let { Fact("Sample", "${n(it.rows)} rows, effective ${n(it.effectiveRows)}, required ${n(it.requiredRows)}; adequate ${yesNo(it.adequate)}") },
            rel?.power?.let { Fact("Power", "MDE ${n(it.mde)}, power at the observed effect ${n(it.powerAtObserved)} (target ${n(it.targetPower)})") },
            rel?.foldStability?.let { Fact("Fold stability", "stable ${yesNo(it.stable)}, CV ${n(it.cv)}, same sign ${n(it.sameSignShare)}") },
            Fact("Purged CV passed", yesNo(e.statistics.purgedCvPassed)),
        ),
        charts = listOfNotNull(
            rel?.foldStability?.values?.takeIf { it.isNotEmpty() }?.let { vals ->
                ChartSpec.Bars("Effect per chronological block", vals.mapIndexed { i, v -> "block ${i + 1}" to v }, effect?.nullLevel, "nats")
            },
        ),
    )

    e.sensitivity?.let { s ->
        out += DetailSection(
            title = "Sensitivity",
            badges = listOf(Badge(s.classification.ifEmpty { "unknown" }, if (s.classification == "stable") Tone.Verified else Tone.Uncertain)),
            facts = listOf(
                Fact("Supported share", n(s.supportedShare)),
                Fact("Computable share", n(s.computedShare)),
                Fact("Failing dimensions", s.failingDimensions.joinToString().ifEmpty { "none" }),
            ),
            charts = listOfNotNull(s.supportedShare?.let { ChartSpec.Share("Variants that still support the finding", it, 0.8) }),
        )
    }

    e.adversarial?.let { a ->
        val gates = listOfNotNull(
            a.regimeSpecific?.let { "regime_specific" to it },
            a.beyondOwn?.let { "beyond_own" to it },
        )
        out += DetailSection(
            title = "Placebos and adversarial controls",
            badges = listOf(Badge("controls ${if (a.passed == true) "passed" else if (a.passed == false) "failed" else "not run"}",
                if (a.passed == true) Tone.Verified else if (a.passed == false) Tone.Failure else Tone.Neutral)),
            facts = a.checks.map { c ->
                Fact(c.name, "${if (c.passed == true) "passed" else if (c.passed == false) "FAILED" else "—"}; p ${n(c.p)} at level ${n(c.level)}" +
                    if (c.status.isNotBlank()) "; ${c.status}" else "")
            } + gates.map { (name, g) -> Fact("M10 gate $name", jsonText(g)) },
        )
    }

    e.sign?.let { s ->
        out += DetailSection(
            title = "Direction",
            facts = listOf(
                Fact("Sign stage", yesNo(s.passed)),
                Fact("Magnitude only", yesNo(s.magnitudeOnly)),
            ) + (jsonObject(s.consistency, "by_scope")?.let { listOf(Fact("By scope", jsonText(it))) }
                ?: (s.consistency?.get("by_scope") as? JsonArray)?.let { listOf(Fact("By scope", jsonText(it))) } ?: emptyList()),
            paragraphs = if (s.magnitudeOnly == true) listOf("Magnitude dependence only: no direction is claimed.") else emptyList(),
        )
    }

    e.holdout?.let { h ->
        out += DetailSection(
            title = "Untouched holdout",
            badges = listOf(Badge(h.status.ifEmpty { "unknown" }, when (h.passed) { true -> Tone.Verified; false -> Tone.Failure; null -> Tone.Neutral })),
            facts = listOfNotNull(
                h.holdout?.let { Fact("Holdout", it) },
                h.partnerHoldout?.let { Fact("Partner holdout", it) },
                Fact("Passed", yesNo(h.passed)),
            ) + h.result.facts(),
            paragraphs = listOf("Aggregate result only: the client never receives holdout observations."),
            links = listOfNotNull(h.holdout?.let { "Open holdout" to Target.Holdout(it) }),
        )
    }

    if (e.replication.isNotEmpty()) {
        out += DetailSection(
            title = "Replication",
            facts = e.replication.map { r ->
                Fact(r.dataset, "${r.status}; value ${n(r.valueNats)} vs null ${n(r.nullMeanNats)} nats; p ${n(r.p)}; ${r.rowsTested ?: "—"} rows" +
                    (if (r.sameSource == true) "; same data source (not independent)" else ""))
            },
        )
    }

    val lineage = e.datasetLineage
    out += DetailSection(
        title = "Provenance and reproduction",
        facts = listOf(
            Fact("Report", rep.recordId),
            Fact("Run", p.runId),
            Fact("Report hash verified", yesNo(verified)),
            Fact("Result hash", p.resultHash),
            Fact("Code", "${e.code.verification} @ ${e.code.commit ?: "—"}"),
            Fact("Configuration hash", e.configurationHash),
            Fact("Fit interval", e.intervals.fit.joinToString(" → ") { utc(it) }),
            Fact("Test interval", e.intervals.test.joinToString(" → ") { utc(it) }),
            Fact("Cross-validation", e.intervals.cv),
        ) + e.configuration.map { Fact("config.${it.key}", jsonText(it.value)) } +
            lineage.facts(skip = setOf("first_bar", "last_bar", "condition")) +
            listOfNotNull(
                (lineage?.get("first_bar") as? JsonPrimitive)?.doubleOrNull?.let { Fact("First bar", formatUtc(it)) },
                (lineage?.get("last_bar") as? JsonPrimitive)?.doubleOrNull?.let { Fact("Last bar", formatUtc(it)) },
            ) + e.stageRecords.map { Fact("stage ${it.key}", it.value) },
        paragraphs = rep.limitations.map { "Limitation: $it" },
    )
    return out
}

private val TemplateStageOrder = listOf("integrity", "reproduction", "placebo", "holdout")

/**
 * M22: a template verification has four stages (integrity, reproduction, placebo,
 * holdout) and no reliability, sensitivity or direction stage, so it gets its own
 * section instead of empty M9 ones.
 */
private fun templateTestSection(
    stages: Map<String, ai.thanos.core.network.StageResultDto>,
    e: ai.thanos.core.network.InfinityEvidenceDto,
): DetailSection {
    val t = e.template
    val r = e.researchResult
    return DetailSection(
        title = "Template test",
        // The report's stage map arrives in key order; show the verifier's own order.
        badges = stages.entries.sortedBy { e -> TemplateStageOrder.indexOf(e.key).let { if (it < 0) TemplateStageOrder.size else it } }.map { (name, st) ->
            Badge("$name ${when (st.passed) { true -> "passed"; false -> "failed"; null -> "not run" }}",
                when (st.passed) { true -> Tone.Verified; false -> Tone.Failure; null -> Tone.Neutral })
        },
        facts = listOfNotNull(
            jsonString(t, "id")?.let { Fact("Template", it) },
            jsonString(t, "family")?.let { Fact("Family", it) },
            jsonString(t, "prediction")?.let { Fact("Prediction", it) },
            jsonString(t, "falsification")?.let { Fact("Falsified if", it) },
            jsonString(r, "status")?.let { Fact("Research result", it) },
            r?.get("primary_p")?.let { Fact("Research primary p", jsonText(it)) },
            r?.get("rows")?.let { Fact("Research rows", jsonText(it)) },
            e.cycle?.let { Fact("Cycle seed and null runs", jsonText(it)) },
        ) + (jsonObject(r, "parameters")?.entries?.map { Fact("fixed ${it.key}", jsonText(it.value)) } ?: emptyList()),
        paragraphs = listOf(
            "The holdout test fixes thresholds, sides and coefficients from the research result; only the " +
                "statistic and its null are computed on the forward holdout, once per configuration.",
            "No stress suite and no cost model: the template verifier never assigns robust_under_stress, " +
                "so a template result cannot pass the strategy gate.",
        ),
    )
}

/** M22: the GP complexity/validation-loss Pareto front, when the equation came from GP-2. */
internal fun paretoFront(equation: JsonObject?): List<JsonObject> =
    (equation?.get("pareto_front") as? JsonArray).orEmpty().mapNotNull { it as? JsonObject }

private fun paretoFacts(equation: JsonObject?): List<Fact> {
    val front = paretoFront(equation)
    if (front.isEmpty()) return emptyList()
    val ref = jsonObject(equation, "refinement")
    return front.map { m ->
        val c = jsonText(m["complexity"])
        Fact("Pareto c=$c${if (jsonBool(m, "selected") == true) " (selected)" else ""}",
            "${jsonString(m, "structure").orEmpty()}; validation loss ${n(jsonDouble(m, "validation_loss"))}, " +
                "train loss ${n(jsonDouble(m, "train_loss"))}, score ${n(jsonDouble(m, "score"))}" +
                if (jsonBool(m, "constants_refined") == true) "; constants refined" else "")
    } + listOfNotNull(
        jsonString(equation, "selection")?.let { Fact("Selection", it) },
        ref?.let { Fact("Constant refinement", "accepted ${yesNo(jsonBool(it, "accepted"))}; validation MSE " +
            "${n(jsonDouble(it, "validation_mse_before"))} → ${n(jsonDouble(it, "validation_mse_after"))}") },
    )
}

private fun paretoChart(equation: JsonObject?): ChartSpec? {
    val bars = paretoFront(equation).mapNotNull { m ->
        jsonDouble(m, "validation_loss")?.takeIf { it.isFinite() }?.let {
            "c=${jsonText(m["complexity"])}${if (jsonBool(m, "selected") == true) " ✓" else ""}" to it
        }
    }
    return if (bars.isEmpty()) null else ChartSpec.Bars(
        "Pareto front: validation loss (share of target variance) by complexity", bars, null, "of variance")
}

private fun stageRow(v: VerificationDetailDto?, latest: VerificationRow?): List<StageCell> =
    v?.progress?.stages?.map { StageCell(it.stage, V.stage(it.done, it.passed)) } ?: latest?.stages.orEmpty()

/**
 * The finding detail: sixteen sections from the record, its linked hypothesis,
 * its verification reports and the contradictions on its subject. A section
 * with nothing from the backend says so instead of being filled.
 */
/** M14: the template a finding tested, its fitted parameters and test statistic. */
private fun templateFacts(template: JsonObject?, model: JsonObject?): List<Fact> {
    if (template == null) return emptyList()
    return listOfNotNull(
        jsonString(template, "template")?.let { Fact("Template", it) },
        jsonString(model, "discipline")?.let { Fact("Discipline", it.replace('_', ' ')) },
        jsonString(model, "model")?.let { Fact("Model", it) },
        jsonString(model, "reference")?.let { Fact("Reference", it) },
        jsonString(model, "prediction")?.let { Fact("Prediction", it) },
        jsonString(model, "falsification")?.let { Fact("Falsified if", it) },
        jsonString(template, "status")?.let { Fact("Template test", it) },
        template["primary_p"]?.let { Fact("Primary p", jsonText(it)) },
        template["placebo"]?.let { Fact("Placebo run", jsonText(it)) },
    ) + (jsonObject(template, "parameters")?.entries?.map { Fact("fitted ${it.key}", jsonText(it.value)) } ?: emptyList()) +
        (jsonObject(template, "statistic")?.entries?.map { Fact("statistic ${it.key}", jsonText(it.value)) } ?: emptyList())
}

private fun templateNotes(kind: String, template: JsonObject?, model: JsonObject?): List<String> {
    if (template == null) return emptyList()
    val notes = mutableListOf("The template fixes the model's form and predicted sign in advance; the data only refits " +
        "its coefficients. The mapping of model quantities to market variables is an analogy, not a mechanism.")
    if (kind == "model_test") {
        notes += "M9 does not verify model_test records: this template's claim is not one linear equation. The M22 " +
            "template verifier checks integrity, reproduction and the placebo, then tests the claim once on a forward " +
            "holdout with the research coefficients fixed. Its best verdict is out_of_sample_supported, never " +
            "robust_under_stress."
    }
    (model?.get("limitations") as? JsonArray)?.forEach { notes += "Template limitation: ${jsonText(it)}" }
    return notes
}

fun findingDetail(
    record: RecordDto,
    verified: Boolean,
    hypothesis: JsonObject?,
    question: RecordDto?,
    verifications: List<VerificationRow>,
    latest: VerificationDetailDto?,
    contradictions: List<ContradictionDto>,
): FindingDetail {
    val pl = record.payload
    val relation = jsonObject(pl, "relation")
    val equation = jsonObject(pl, "equation")
    val claim = jsonObject(pl, "claim")
    val subject = jsonString(pl, "subject") ?: jsonString(claim, "subject") ?: record.title
    val condition = jsonObject(relation, "condition")
    val rep = latest?.report
    val ev = rep?.payload?.evidence
    val latestRow = verifications.firstOrNull()
    val none = "No verification report exists for this finding yet."
    val sections = mutableListOf<DetailSection>()

    // 1
    sections += DetailSection(
        title = "1. Identity",
        badges = listOf(V.grade(record.evidenceGrade), Badge(jsonString(pl, "epistemic") ?: "unknown", Tone.Neutral)),
        facts = listOf(
            Fact("Record", record.recordId),
            Fact("Kind", record.kind),
            Fact("Subject", subject),
            Fact("Instrument", "${record.instrument} ${record.timeframe}".trim()),
            Fact("Dataset", record.dataset),
            Fact("Series", record.series),
            Fact("Data end", utc(record.dataEnd)),
            Fact("Created", formatUtc(record.createdAt)),
            Fact("Source", record.source),
            Fact("Record hash verified", yesNo(verified)),
        ),
    )
    // 2
    val q = question?.payload
    sections += DetailSection(
        title = "2. Research question",
        paragraphs = listOfNotNull(jsonString(q, "question") ?: jsonString(hypothesis, "question")).ifEmpty { listOf("The backend linked no question record.") },
        facts = listOfNotNull(jsonString(q, "kind")?.let { Fact("Kind", it) }, question?.let { Fact("Question record", it.recordId) }) +
            (jsonObject(q, "priority")?.let { listOf(Fact("Priority", jsonText(it))) } ?: emptyList()),
    )
    // 3
    val hypSpec = jsonObject(hypothesis, "specification")
    val hypCond = jsonObject(hypSpec, "condition")
    val alt = jsonString(hypothesis, "alternative_hypothesis").orEmpty()
    val levelMismatch = condition != null && (
        (hypCond != null && hypCond != condition) ||
            (hypCond == null && !alt.contains("is ${jsonString(condition, "level")} ("))
        )
    sections += DetailSection(
        title = "3. Hypothesis",
        paragraphs = if (hypothesis == null) listOf("No hypothesis record is linked to this finding.") else listOf(
            "H0: ${jsonString(hypothesis, "null_hypothesis").orEmpty()}",
            "H1: $alt",
        ),
        facts = listOfNotNull(
            jsonString(hypothesis, "id")?.let { Fact("Hypothesis id", it) },
            jsonObject(hypothesis, "evidence_level")?.let { Fact("Evidence level", jsonText(it)) },
            (hypothesis?.get("assumptions") as? JsonArray)?.let { Fact("Assumptions", jsonText(it)) },
            jsonString(hypothesis, "expected_effect")?.let { Fact("Expected effect", it) },
        ),
        warnings = if (levelMismatch) listOf(
            "The linked hypothesis states a different regime level than this finding " +
                "(${jsonString(condition, "feature")} = ${jsonString(condition, "level")}). Hypotheses stored before the M11 " +
                "engine fix were shared between levels; the finding's own condition is the one tested.",
        ) else emptyList(),
    )
    // 4
    val template = jsonObject(pl, "template")
    val model = jsonObject(pl, "model")
    sections += DetailSection(
        title = "4. Relation and feature specification",
        facts = (relation ?: equation).facts(skip = setOf("heterogeneity", "reasons", "pareto_front", "refinement", "selection")) +
            paretoFacts(equation) +
            templateFacts(template, model) +
            (jsonObject(hypothesis, "features")?.let { f -> f.entries.map { Fact("feature ${it.key}", jsonText(it.value)) } } ?: emptyList()) +
            (jsonObject(hypothesis, "targets")?.let { f -> f.entries.map { Fact("target ${it.key}", jsonText(it.value)) } } ?: emptyList()),
        paragraphs = listOf(V.NotCausal) + templateNotes(record.kind, template, model) +
            (if (paretoFront(equation).isNotEmpty()) listOf("GP-2 keeps the complexity/validation-loss Pareto front; " +
                "the selected member is picked on the validation split, and the test split is read once, for it only.") else emptyList()),
        charts = listOfNotNull(paretoChart(equation)),
    )
    // 5
    val effect = ev?.statistics?.reliability?.effect
    sections += DetailSection(
        title = "5. Effect and statistics",
        facts = record.confidence.map { Fact(it.key, jsonText(it.value)) } +
            listOfNotNull(
                relation?.get("train_value_nats")?.let { Fact("Train value (nats)", jsonText(it)) },
                relation?.get("test_value_nats")?.let { Fact("Test value (nats)", jsonText(it)) },
                relation?.get("train_excess_over_null_nats")?.let { Fact("Train excess over null (nats)", jsonText(it)) },
                relation?.get("test_p")?.let { Fact("Test p", jsonText(it)) },
                jsonObject(relation, "heterogeneity")?.let { Fact("Regime heterogeneity", jsonText(it)) },
            ),
        charts = listOfNotNull(
            effect?.let { ef ->
                if (ef.estimate != null && ef.lo != null && ef.hi != null) {
                    ChartSpec.Interval("Verified effect (${ef.measure})", ef.estimate!!, ef.lo!!, ef.hi!!, ef.nullLevel, "nats")
                } else null
            },
        ),
    )
    // 6
    val fdr = ev?.statistics?.reliability?.fdr
    sections += DetailSection(
        title = "6. Multiple testing and FDR",
        facts = (jsonObject(hypothesis, "multiple_testing")?.entries?.map { Fact(it.key, jsonText(it.value)) } ?: emptyList()) +
            listOfNotNull(relation?.get("train_q_bh")?.let { Fact("Scan BH q", jsonText(it)) }) +
            listOfNotNull(fdr?.let { Fact("Verification FDR", "${it.tests ?: "—"} tests, ${it.discoveries ?: "—"} discoveries, " +
                "expected false discoveries at most ${n(it.expectedFalseDiscoveriesAtMost)}") }),
    )
    // 7
    val adv = ev?.adversarial
    sections += DetailSection(
        title = "7. Placebos and negative controls",
        facts = adv?.checks?.map { c -> Fact(c.name, "${if (c.passed == true) "passed" else if (c.passed == false) "FAILED" else "—"}; p ${n(c.p)}") }
            .orEmpty() + listOfNotNull(
            adv?.regimeSpecific?.let { Fact("M10 gate regime_specific", jsonText(it)) },
            adv?.beyondOwn?.let { Fact("M10 gate beyond_own", jsonText(it)) },
        ),
        paragraphs = if (adv == null) listOf("$none The cycle's own placebo results are in its cycle report.") else emptyList(),
    )
    // 8
    val reps = (pl["replications"] as? JsonArray).orEmpty()
    sections += DetailSection(
        title = "8. Replication",
        facts = reps.mapNotNull { it as? JsonObject }.map { r ->
            Fact(jsonString(r, "dataset") ?: "—", "${jsonString(r, "status")}; value ${jsonText(r["value_nats"])} vs null ${jsonText(r["null_mean_nats"])}; p ${jsonText(r["p"])}" +
                if (r["same_source"]?.let { jsonText(it) } == "true") "; same data source" else "")
        },
        paragraphs = if (reps.isEmpty()) listOf("No replication was recorded.") else emptyList(),
    )
    // 9
    sections += DetailSection(
        title = "9. Verification stages",
        facts = verifications.map { Fact(formatUtc(it.at), "${it.verdict.text} · run ${it.runId}") },
        badges = stageRow(latest, latestRow).map { Badge("${it.name}: ${it.status.name}", V.stageTone(it.status)) },
        paragraphs = if (verifications.isEmpty()) listOf(none) else emptyList(),
        links = verifications.take(5).map { "Verification ${it.runId}" to Target.Verification(it.runId) },
    )
    // 10-13 come from the latest report when there is one.
    val fromReport = rep?.let { reportSections(it, latest?.verified) }.orEmpty().associateBy { it.title }
    fun reportPart(n: Int, title: String, key: String) =
        fromReport[key]?.copy(title = "$n. $title") ?: DetailSection("$n. $title", paragraphs = listOf(none))
    // A template report has no reliability stage; its own four stages take this place.
    if (rep?.payload?.method == "template") sections += reportPart(10, "Template test", "Template test")
    else sections += reportPart(10, "Reliability", "Reliability")
    sections += reportPart(11, "Sensitivity", "Sensitivity")
    sections += reportPart(12, "Untouched holdout", "Untouched holdout")
    sections += reportPart(13, "Direction", "Direction")
    // 14
    sections += DetailSection(
        title = "14. Contradictions",
        facts = contradictions.map { Fact(it.recordId, "${it.earlier.claim.conclusion} (${it.earlier.claim.scope}) vs ${it.later.claim.conclusion} (${it.later.claim.scope}); ${it.resolution}") },
        paragraphs = if (contradictions.isEmpty()) listOf("No stored contradiction names this subject.")
        else listOf("Contradictions stay open until resolved by new evidence; the client never resolves them.") +
            contradictions.map { it.reason },
    )
    // 15
    val verdict = rep?.payload?.verdict
    sections += DetailSection(
        title = "15. Classification and why",
        badges = listOfNotNull(verdict?.let(V::verdict), V.grade(record.evidenceGrade)) +
            ((pl["classifications"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.content }?.map(V::classification) ?: emptyList()),
        paragraphs = listOfNotNull(verdict?.let { V.verdictMeaning[it] }) +
            rep?.payload?.reasons.orEmpty().map { "Verification: $it" } +
            ((pl["reasons"] as? JsonArray)?.map { "Cycle: ${jsonText(it)}" } ?: emptyList()) +
            listOfNotNull(jsonString(pl, "status")?.let { "Cycle status: $it" }) +
            record.limitations.map { "Limitation: $it" } +
            listOf("economically_relevant is never assigned by Infinity; Phase 13 eligibility applies independently."),
    )
    // 16
    sections += DetailSection(
        title = "16. Provenance and reproduction",
        facts = listOf(
            Fact("Record hash", record.recordHash),
            Fact("Config hash", record.configHash),
            Fact("Code version", record.codeVersion),
        ) + (fromReport["Provenance and reproduction"]?.facts ?: emptyList()),
        paragraphs = if (rep == null) listOf("$none Reproduction compares a re-run's result hash with a report's.")
        else listOf("Reproduce re-runs every stage on the backend and compares result hashes. A repeated holdout query " +
            "is served from its record and does not spend budget."),
    )

    return FindingDetail(
        recordId = record.recordId,
        title = subject,
        kind = record.kind,
        verified = verified,
        grade = V.grade(record.evidenceGrade),
        sections = sections,
        latestVerification = latestRow,
        canVerify = record.kind == "equation" || record.kind == "information_relation" ||
            templateVerifiable(record.kind, template, model),
    )
}

/**
 * M22: the template verifier takes a model_test record whose template result was
 * statistically interesting, is not a placebo and is not a linear template (those
 * are equations, verified by M9). The backend refuses the rest; this only hides
 * the button.
 */
internal fun templateVerifiable(kind: String, template: JsonObject?, model: JsonObject?): Boolean =
    kind == "model_test" && template != null &&
        jsonString(template, "status") == "statistically_interesting" &&
        jsonBool(template, "placebo") != true &&
        (jsonString(template, "family") ?: jsonString(model, "family")) != "linear"
