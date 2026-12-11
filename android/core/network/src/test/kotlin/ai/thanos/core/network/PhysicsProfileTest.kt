package ai.thanos.core.network

import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import retrofit2.HttpException
import retrofit2.Response

// resources/infinity/physics/m21_*.json are unedited POST /api/v1/infinity/physics/profile
// bodies from the CP-034 capture run (2026-12-11): BTCUSDT H1 research rows before the
// forward holdout cut, and Dukascopy EURUSD M1 whose flat weekend bars fail the data check.
// NaN from the estimator is sent as JSON null.
class PhysicsProfileTest {
    private fun body(name: String): String =
        requireNotNull(javaClass.classLoader.getResource("infinity/physics/$name")) { name }.readText()

    @Test
    fun aReliableProfileReadsOnlyResearchRows() {
        val p = infinityJson.decodeFromString(PhysicsProfileDto.serializer(), body("m21_physics_profile_btc.json"))
        assertEquals("binance_btcusdt_h1@4ae0df5a69d75452c9b7", p.dataset)
        assertEquals(17543, p.researchRows)
        assertEquals(1735689600L, p.holdoutCut)
        assertTrue(p.dataEnd!! < p.holdoutCut!!)
        assertEquals("infinity-physics-1", p.version)
        assertEquals(19, p.surrogates)
        assertTrue(p.dataCheck.reliable)
        assertNull(p.dataCheck.reason)
        assertEquals(
            listOf(
                "dfa_alpha", "mfdfa_width", "permutation_entropy", "sample_entropy",
                "bds_w2", "time_reversal", "lyapunov_lambda1", "correlation_dimension_m6",
            ),
            p.measurements.map { it.name },
        )
        assertTrue(p.measurements.all { it.reliable })
        val width = p.measurements.single { it.name == "mfdfa_width" }
        assertEquals("shuffled", width.surrogate)
        assertEquals(16384, width.rows)
        assertTrue(width.value!! > width.nullMedian!!)
        assertEquals("above the shuffled surrogates (p=0.05)", width.reading)
        val d2 = p.correlationDimension
        assertEquals(5, d2.byDimension.size)
        assertFalse(d2.saturation.saturated)
        assertTrue(d2.saturation.reason.startsWith("D2 still changes"))
        assertTrue(p.note.contains("not tested claims"))
    }

    @Test
    fun flatFillerBarsMarkEveryMeasurementUnreliable() {
        val p = infinityJson.decodeFromString(PhysicsProfileDto.serializer(), body("m21_physics_profile_eur_unreliable.json"))
        assertEquals("EURUSD", p.instrument)
        assertNull(p.holdoutCut)
        assertFalse(p.dataCheck.reliable)
        assertEquals(2880, p.dataCheck.longestRun)
        assertEquals(0.01, p.dataCheck.limit, 0.0)
        assertTrue(p.dataCheck.reason!!.contains("exactly zero"))
        assertTrue(p.measurements.none { it.reliable })
        assertTrue(p.measurements.all { it.reading == "not reliable on this series (see data_check)" })
        // The estimator had no scaling range: null stays null.
        val d2 = p.measurements.single { it.name == "correlation_dimension_m6" }
        assertNull(d2.value)
        assertNull(d2.z)
        assertTrue(p.correlationDimension.byDimension.values.all { it == null })
        assertNull(p.correlationDimension.saturation.plateau)
        assertEquals("too few dimensions", p.correlationDimension.saturation.reason)
    }

    @Test
    fun theRequestCarriesItsDefaultsAndValidationFailuresStayReadable() {
        val req = infinityJson.parseToJsonElement(
            infinityJson.encodeToString(PhysicsProfileRequestDto("binance_btcusdt_h1")),
        ).jsonObject
        assertEquals(setOf("dataset", "surrogates", "seed"), req.keys)
        assertEquals("19", req.getValue("surrogates").jsonPrimitive.content)
        val error = HttpException(
            Response.error<Any>(422, body("m21_physics_profile_invalid.json").toResponseBody("application/json".toMediaType())),
        )
        val failure = apiFailure(error)
        assertEquals(422, failure.httpStatus)
        assertEquals("validation_error", failure.code)
        assertEquals("Request validation failed", failure.message)
    }
}
