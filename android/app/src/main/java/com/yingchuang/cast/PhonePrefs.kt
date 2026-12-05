package com.yingchuang.cast

import android.content.Context
import android.content.SharedPreferences
import org.json.JSONArray
import org.json.JSONObject

/** 一台曾经连上过的电脑。 */
data class PairedDevice(
    val name: String,
    val host: String,
    val port: Int,
    val code: String,
    val lastUsed: Long,
    /** 上次握手用过的二维码 token；token 轮换后仍有宽限期，重连先用它。 */
    val token: String = "",
)

/**
 * 手机端自己的设置。
 *
 * 只放"手机侧真正生效"的项：画质档位、静音出声、触控手感、后台行为、悬浮窗。
 * 电脑端的画笔、录屏、水印这些不在这里，也不该在手机界面里重复。
 */
class PhonePrefs private constructor(private val sp: SharedPreferences) {

    companion object {
        private const val NAME = "yingchuang_settings"

        @Volatile
        private var single: PhonePrefs? = null

        fun of(ctx: Context): PhonePrefs =
            single ?: synchronized(this) {
                single ?: PhonePrefs(
                    ctx.applicationContext.getSharedPreferences(NAME, Context.MODE_PRIVATE)
                ).also { single = it }
            }
    }

    // ---------------------------------------------------------------- 画质
    /** native / 1080p / 720p —— 长边像素由 CastService 换算，和电脑端下发的档位是同一套。 */
    var resolution: String
        get() = sp.getString("resolution", "native") ?: "native"
        set(v) = sp.edit().putString("resolution", v).apply()

    var fps: Int
        get() = sp.getInt("fps", 30)
        set(v) = sp.edit().putInt("fps", v.coerceIn(10, 60)).apply()

    var bitrateMbps: Int
        get() = sp.getInt("bitrate", 32)
        set(v) = sp.edit().putInt("bitrate", v.coerceIn(2, 50)).apply()

    /** h264 / h265 / av1 */
    var codec: String
        get() = sp.getString("codec", "h264") ?: "h264"
        set(v) = sp.edit().putString("codec", v).apply()

    // ---------------------------------------------------------------- 声音
    /** 手机静音时电脑端仍然有声音（音频采集发生在静音之前）。保留以兼容旧配置。 */
    var audioWhenMuted: Boolean
        get() = sp.getBoolean("audio_muted", true)
        set(v) = sp.edit().putBoolean("audio_muted", v).apply()

    /** 投屏期间把手机媒体音量压到 0，断开后还原。 */
    var mutePhoneOnCast: Boolean
        get() = sp.getBoolean("mute_on_cast", true)
        set(v) = sp.edit().putBoolean("mute_on_cast", v).apply()

    /** 投屏前保存的媒体音量，-1 表示没有需要还原的值；进程被杀也能还原。 */
    var castSavedVolume: Int
        get() = sp.getInt("cast_saved_volume", -1)
        set(v) = sp.edit().putInt("cast_saved_volume", v).apply()

    // ---------------------------------------------------------------- 交互
    /** 1～10，越大越灵敏：同样的手指位移，电脑端鼠标跟得更快。 */
    var touchSensitivity: Int
        get() = sp.getInt("touch_sens", 5)
        set(v) = sp.edit().putInt("touch_sens", v.coerceIn(1, 10)).apply()

    var autoReconnect: Boolean
        get() = sp.getBoolean("auto_reconnect", true)
        set(v) = sp.edit().putBoolean("auto_reconnect", v).apply()

    /** 投屏时允许手机熄屏（熄屏后仍然继续推流）。 */
    var allowScreenOff: Boolean
        get() = sp.getBoolean("allow_screen_off", false)
        set(v) = sp.edit().putBoolean("allow_screen_off", v).apply()

    var floatWidget: Boolean
        get() = sp.getBoolean("float_widget", true)
        set(v) = sp.edit().putBoolean("float_widget", v).apply()

    var hardwareCodec: Boolean
        get() = sp.getBoolean("hw_codec", true)
        set(v) = sp.edit().putBoolean("hw_codec", v).apply()

    /** 长边像素：0 表示不缩放，用屏幕原生分辨率。 */
    fun sidePx(): Int = when (resolution) {
        "1080p" -> 1920
        "720p" -> 1280
        else -> 0
    }

    // ------------------------------------------------------------ 相机（拍照/取景）
    /** 相机页拍照是否优先 4K。 */
    var cameraPhoto4k: Boolean
        get() = sp.getBoolean("camera_photo_4k", true)
        set(v) = sp.edit().putBoolean("camera_photo_4k", v).apply()

    /** 相机页 JPEG 质量：100 高画质 / 95 标准。 */
    var cameraPhotoQuality: Int
        get() = sp.getInt("camera_photo_quality", 100)
        set(v) = sp.edit().putInt("camera_photo_quality", v.coerceIn(90, 100)).apply()

    /** 相机页取景是否用 4K；关掉用 1080p，更省电、更稳。 */
    var cameraPreview4k: Boolean
        get() = sp.getBoolean("camera_preview_4k", false)
        set(v) = sp.edit().putBoolean("camera_preview_4k", v).apply()

    // ---------------------------------------------------------------- 设备
    fun devices(): MutableList<PairedDevice> {
        val raw = sp.getString("devices", "[]") ?: "[]"
        val out = ArrayList<PairedDevice>()
        runCatching {
            val arr = JSONArray(raw)
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                val host = o.optString("host")
                if (host.isBlank()) continue
                out.add(
                    PairedDevice(
                        o.optString("name", "电脑"),
                        host,
                        o.optInt("port", 8788),
                        o.optString("code", ""),
                        o.optLong("last", 0L),
                        o.optString("token", ""),
                    )
                )
            }
        }
        out.sortByDescending { it.lastUsed }
        return out
    }

    private fun save(list: List<PairedDevice>) {
        val arr = JSONArray()
        for (d in list) {
            arr.put(
                JSONObject().apply {
                    put("name", d.name)
                    put("host", d.host)
                    put("port", d.port)
                    put("code", d.code)
                    put("token", d.token)
                    put("last", d.lastUsed)
                }
            )
        }
        sp.edit().putString("devices", arr.toString()).apply()
    }

    /** 同一台电脑（按 IP 认）只留一条，连一次就把名字和配对码更新成最新的。 */
    fun remember(host: String, port: Int, name: String, code: String, token: String = "") {
        val list = devices().filterNot { it.host == host }
        val merged = ArrayList<PairedDevice>()
        merged.add(PairedDevice(name, host, port, code, System.currentTimeMillis(), token))
        merged.addAll(list.take(19))
        save(merged)
    }

    fun rename(host: String, name: String) {
        val list = devices().map { if (it.host == host) it.copy(name = name) else it }
        save(list)
    }

    fun forget(host: String) {
        save(devices().filterNot { it.host == host })
    }
}
