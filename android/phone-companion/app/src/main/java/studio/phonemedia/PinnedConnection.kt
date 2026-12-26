package studio.phonemedia

import java.net.URL
import java.net.InetAddress
import java.net.Inet4Address
import java.security.MessageDigest
import java.security.cert.X509Certificate
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager

object PinnedConnection {
    fun openPinned(host: String, pin: String, path: String, connectTimeoutMs: Int = 15000, readTimeoutMs: Int = 60000): HttpsURLConnection {
        require(pin.matches(Regex("[a-f0-9]{64}"))) { "Invalid certificate pin format" }
        require(path in setOf("/pair", "/unpair", "/preview-bundle", "/original", "/requested-original", "/scope", "/hashes", "/work", "/work/complete", "/status", "/trash-queue", "/trash-confirm")) { "Unsupported path: $path" }
        val parts = host.split(":")
        require(parts.size == 2 && parts[1].toIntOrNull()?.let { it in 1..65535 } == true) { "Invalid host: $host" }
        val address = InetAddress.getByName(parts[0])
        require(address is Inet4Address) { "Host must be IPv4: ${parts[0]}" }
        val octets = address.address.map { it.toInt() and 0xff }
        val tailscaleRange = octets[0] == 100 && octets[1] in 64..127
        require(address.isLoopbackAddress || address.isSiteLocalAddress || tailscaleRange) { "Address outside private/Tailscale/USB range: ${parts[0]}" }
        val manager = object : X509TrustManager {
            override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
            override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) {
                throw java.security.cert.CertificateException("Client certificates are not accepted")
            }
            override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
                if (chain.isEmpty()) throw java.security.cert.CertificateException("Missing server certificate")
                chain[0].checkValidity()
                val actual = MessageDigest.getInstance("SHA-256").digest(chain[0].encoded)
                    .joinToString("") { "%02x".format(it.toInt() and 0xff) }
                if (!MessageDigest.isEqual(actual.toByteArray(), pin.toByteArray()))
                    throw java.security.cert.CertificateException("Certificate does not match")
            }
        }
        val context = SSLContext.getInstance("TLS").apply { init(null, arrayOf(manager), null) }
        val connection = URL("https://$host$path").openConnection() as HttpsURLConnection
        connection.sslSocketFactory = context.socketFactory
        connection.hostnameVerifier = javax.net.ssl.HostnameVerifier { _, _ -> true }
        connection.connectTimeout = connectTimeoutMs
        connection.readTimeout = readTimeoutMs
        connection.requestMethod = "POST"
        connection.doOutput = true
        return connection
    }
}
