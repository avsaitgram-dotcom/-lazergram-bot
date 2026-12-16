package com.lazergram.api

import java.net.HttpURLConnection
import java.net.URL
import org.json.JSONObject

/** Small synchronous API wrapper. Call from Dispatchers.IO, never the Android main thread. */
class LazergramApi(private val baseUrl: String) {
    private fun post(path: String, data: JSONObject, token: String? = null): JSONObject {
        val connection = (URL(baseUrl.trimEnd('/') + path).openConnection() as HttpURLConnection)
        connection.requestMethod = "POST"
        connection.connectTimeout = 15000
        connection.readTimeout = 15000
        connection.doOutput = true
        connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
        if (token != null) connection.setRequestProperty("Authorization", "Bearer $token")
        connection.outputStream.use { it.write(data.toString().toByteArray(Charsets.UTF_8)) }
        val stream = if (connection.responseCode in 200..299) connection.inputStream else connection.errorStream
        val result = stream.bufferedReader(Charsets.UTF_8).use { it.readText() }
        connection.disconnect()
        return JSONObject(result)
    }

    fun requestCode(phone: String) = post("/request_code", JSONObject().put("phone", phone))
    fun verify(phone: String, code: String) = post("/verify", JSONObject().put("phone", phone).put("code", code))
    fun register(token: String, firstName: String, lastName: String, username: String, avatarUrl: String = "") =
        post("/register", JSONObject().put("token", token).put("first_name", firstName)
            .put("last_name", lastName).put("username", username).put("avatar_url", avatarUrl), token)
    fun addContact(token: String, username: String) =
        post("/contacts/add", JSONObject().put("username", username), token)
    fun sendMessage(token: String, recipientId: Long, body: String) =
        post("/messages/send", JSONObject().put("recipient_id", recipientId).put("body", body), token)
}
