package ai.thanos.app

import org.junit.Assert.assertEquals
import org.junit.Test

// M28 emulator smoke test: after signing in, Quant Lab still showed the "unauthenticated" left
// by the load made before sign-in, although every later request succeeded.
class WorkspaceMessageTest {
    private val unauth = "unauthenticated: a valid bearer token is required"

    @Test
    fun aCleanLoadClearsTheErrorOfAnEarlierLoad() {
        assertEquals("", nextWorkspaceMessage(unauth, unauth, null, false))
    }

    @Test
    fun aCleanLoadKeepsWhatAnActionWrote() {
        val done = "Target EURUSD H1 set. Research outside the targets is refused."
        assertEquals(done, nextWorkspaceMessage(done, unauth, null, false))
        assertEquals(done, nextWorkspaceMessage(done, "", null, false))
    }

    @Test
    fun aLoadErrorReplacesTheMessageAndOfflineClearsIt() {
        assertEquals(unauth, nextWorkspaceMessage("old", "", unauth, false))
        assertEquals("", nextWorkspaceMessage(unauth, unauth, null, true))
    }
}
