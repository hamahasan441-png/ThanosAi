package ai.thanos.domain.infinity

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

// Explicit test data built in this file, not backend output.
class IdeaLabFormsTest {
    private val ok = IdeaDraft(title = " Volume and range ", description = "Big volume, bigger next range", market = "btcusdt", timeframe = "h1")

    @Test
    fun titleAndDescriptionAreRequiredAndNothingIsSentOtherwise() {
        val (input, errors) = validateIdea(IdeaDraft())
        assertNull(input)
        assertEquals(listOf("A title is required.", "A description is required."), errors)
    }

    @Test
    fun valuesAreTrimmedAndListsAreOnePerLine() {
        val (input, errors) = validateIdea(ok.copy(observations = "first\n\n  second  \n"))
        assertTrue(errors.isEmpty())
        input!!
        assertEquals("Volume and range", input.title)
        assertEquals("BTCUSDT", input.market)
        assertEquals("H1", input.timeframe)
        assertEquals(listOf("first", "second"), input.observations)
        assertNull(input.domain)
    }

    @Test
    fun boundsMatchTheBackend() {
        assertTrue(validateIdea(ok.copy(timeframe = "H2")).second.single().startsWith("Timeframe must be one of"))
        assertTrue(validateIdea(ok.copy(assumptions = (1..21).joinToString("\n"))).second.single().contains("at most 20"))
        assertTrue(validateIdea(ok.copy(title = "x".repeat(301))).second.single().contains("300"))
        assertTrue(validateIdea(ok.copy(expression = "x".repeat(1001))).second.single().contains("1000"))
    }

    @Test
    fun aRevisionCarriesOnlyChangedFieldsAndAClearedFieldIsSentEmpty() {
        val changed = ideaChanges(ok.copy(domain = "crypto"), validateIdea(ok.copy(instructions = "H1 only")).first!!)
        assertEquals(IdeaChanges(domain = "", instructions = "H1 only"), changed)
        assertTrue(ideaChanges(ok, validateIdea(ok).first!!).isEmpty)
        val lists = ideaChanges(ok.copy(alternatives = "a"), validateIdea(ok).first!!)
        assertEquals(emptyList<String>(), lists.alternatives)
    }

    @Test
    fun formalizingNeedsAnswersAndADatasetAndATestableCandidate() {
        val c = Candidate("kr_1", "magnitude", "s", "w", "why", "f", "t", emptyList(), true, null, listOf("magnitude"))
        val errors = validateFormalize(c, emptyMap(), emptyList())
        assertEquals(2, errors.size)
        assertTrue(errors[0].contains("nothing is assumed"))
        assertTrue(validateFormalize(c, mapOf("magnitude" to "any"), listOf("a@1")).isEmpty())
        assertTrue(validateFormalize(c, mapOf("magnitude" to "any"), (1..7).map { "d$it@1" }).single().contains("At most 6"))
        val untestable = c.copy(testableNow = false, notTestableReason = "no order-book data")
        assertTrue(validateFormalize(untestable, mapOf("magnitude" to "x"), listOf("a@1")).single().contains("no order-book data"))
    }
}
