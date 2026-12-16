package ai.thanos.feature.embedded

/** A reversible stand-in for the Keystore cipher; tests check what reaches the store. */
class FakeBox : SecretBox {
    var broken = false
    override fun seal(plain: String) = "sealed:" + plain.reversed()
    override fun open(sealed: String): String {
        check(!broken) { "key invalidated" }
        return sealed.removePrefix("sealed:").reversed()
    }
}

class MapStore : SealedStore {
    val map = mutableMapOf<String, String>()
    override fun get(name: String) = map[name]
    override fun put(name: String, value: String) { map[name] = value }
    override fun remove(name: String) { map.remove(name) }
}

/** Replies are scripted; every call is recorded, with the keys JSON it received. */
class FakeBridge : PythonBridge {
    val calls = mutableListOf<String>()
    var keysSeen = mutableListOf<String>()
    var passwordsSeen = mutableListOf<String>()
    var owner = false
    var startReply: (Int) -> String = { port -> """{"state":"running","host":"127.0.0.1","port":$port,"error":"","threads":["thanos-api"]}""" }
    var ownerReply: String? = null
    private var running = false

    override fun start(home: String, port: Int, providerKeysJson: String): String {
        calls += "start"; keysSeen += providerKeysJson
        val r = startReply(port)
        running = r.contains("\"running\"")
        return r
    }
    override fun stop(): String { calls += "stop"; running = false; return """{"state":"stopped"}""" }
    var statusReply: (() -> String)? = null
    override fun status(): String {
        calls += "status"
        statusReply?.let { return it() }
        return if (running) """{"state":"running","port":8765}""" else """{"state":"stopped"}"""
    }
    override fun hasOwner(home: String): String { calls += "hasOwner"; return """{"ok":true,"owner":$owner}""" }
    override fun createOwner(home: String, username: String, password: String): String {
        calls += "createOwner"; passwordsSeen += password
        ownerReply?.let { return it }
        if (owner) return """{"ok":false,"code":"already_bootstrapped","message":"users already exist"}"""
        owner = true
        return """{"ok":true,"username":"$username"}"""
    }

    /** WP0: how many sessions were minted, and the scripted reply. A fresh token
     * each time, so a 401 refresh returns a token that differs from the stale one. */
    var localSessions = 0
    var localSessionReply: ((Int) -> String)? = null
    override fun localSession(home: String): String {
        calls += "localSession"; localSessions += 1
        localSessionReply?.let { return it(localSessions) }
        if (!owner) owner = true // the backend bootstraps the sole owner on first use
        return """{"ok":true,"token":"tok-$localSessions","username":"owner","session_id":"s$localSessions","expires_at":1.0}"""
    }

    /** Running state at each data call: the Python side refuses while running. */
    val runningAtDataCall = mutableListOf<Boolean>()
    var dataReply: String = """{"ok":true,"files":4,"bytes":2500000,"previous_kept_at":"/data/thanos.before-import"}"""
    override fun exportData(home: String, dest: String, passphrase: String): String {
        calls += "export"; passwordsSeen += passphrase; runningAtDataCall += running
        return dataReply
    }
    override fun importData(home: String, src: String, passphrase: String): String {
        calls += "import"; passwordsSeen += passphrase; runningAtDataCall += running
        return dataReply
    }
}
