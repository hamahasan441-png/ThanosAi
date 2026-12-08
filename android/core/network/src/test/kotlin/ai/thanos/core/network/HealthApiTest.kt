package ai.thanos.core.network

import org.junit.Assert.fail
import org.junit.Test

class HealthApiTest {
    @Test
    fun rejectsPublicHttp() {
        try {
            validateBaseUrl("http://example.com/api/")
            fail("expected IllegalArgumentException")
        } catch (_: IllegalArgumentException) {
        }
    }

    @Test
    fun rejectsCredentialsInUrl() {
        try {
            validateBaseUrl("https://user:secret@example.com/api/")
            fail("expected IllegalArgumentException")
        } catch (_: IllegalArgumentException) {
        }
    }

    @Test
    fun allowsLocalEmulatorUrl() {
        validateBaseUrl("http://10.0.2.2:8000/api/v1/")
    }
}
