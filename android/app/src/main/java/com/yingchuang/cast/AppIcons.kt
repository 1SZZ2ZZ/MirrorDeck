package com.yingchuang.cast

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.util.Base64
import android.util.Log
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.FileOutputStream
import java.util.concurrent.ConcurrentHashMap

/**
 * 应用图标：通知卡上要显示的是真图标，不是首字母。
 *
 * 伴侣通道直接把图标编成 base64 随通知推过去；
 * USB/ADB 通道拿不到，就让电脑发一条广播过来，手机把图标写进自己的外部目录，电脑再 pull。
 */
object AppIcons {

    private const val SIZE = 72

    private val memo = ConcurrentHashMap<String, String>()
    private val bitmaps = ConcurrentHashMap<String, Bitmap>()

    fun bitmap(ctx: Context, pkg: String): Bitmap? {
        bitmaps[pkg]?.let { return it }
        return try {
            val drawable = ctx.packageManager.getApplicationIcon(pkg)
            val bmp = Bitmap.createBitmap(SIZE, SIZE, Bitmap.Config.ARGB_8888)
            val canvas = Canvas(bmp)
            drawable.setBounds(0, 0, SIZE, SIZE)
            drawable.draw(canvas)
            bitmaps[pkg] = bmp
            bmp
        } catch (e: Exception) {
            Log.w("AppIcons", "icon $pkg: ${e.message}")
            null
        }
    }

    fun base64(ctx: Context, pkg: String): String? {
        memo[pkg]?.let { return it }
        val bmp = bitmap(ctx, pkg) ?: return null
        val out = ByteArrayOutputStream()
        bmp.compress(Bitmap.CompressFormat.PNG, 100, out)
        val text = Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
        memo[pkg] = text
        return text
    }

    fun writePng(ctx: Context, pkg: String, dir: File): Boolean {
        val bmp = bitmap(ctx, pkg) ?: return false
        return try {
            FileOutputStream(File(dir, "$pkg.png")).use {
                bmp.compress(Bitmap.CompressFormat.PNG, 100, it)
            }
            true
        } catch (e: Exception) {
            Log.w("AppIcons", "write $pkg: ${e.message}")
            false
        }
    }
}

/**
 * 电脑端在 USB 通道下没有图标信息，用
 * `adb shell am broadcast -a com.yingchuang.cast.ICONS --es pkgs a,b`
 * 让手机把图标写进 /sdcard/Android/data/com.yingchuang.cast/files/icons/。
 */
class IconReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val dir = context.getExternalFilesDir("icons") ?: return
        if (!dir.exists()) dir.mkdirs()
        val pkgs = intent.getStringExtra("pkgs").orEmpty()
            .split(',')
            .map { it.trim() }
            .filter { it.isNotEmpty() }
        if (pkgs.isEmpty()) return
        var ok = 0
        for (pkg in pkgs.distinct()) {
            if (AppIcons.writePng(context, pkg, dir)) ok++
        }
        Log.i("IconReceiver", "icons ${ok}/${pkgs.size} -> ${dir.absolutePath}")
    }
}

/**
 * 数据线 / 无线 ADB 通道下的播放指令。
 *
 * 播放键、上一首下一首电脑端直接用系统媒体键就能按；±10 秒和拖进度条系统键做不到，
 * 就发
 * `adb shell am broadcast -a com.yingchuang.cast.MEDIA --es act skip --ei sec 10`
 * 过来，由 App 用自己的 MediaController 精确 seek。
 */
class MediaCmdReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val act = intent.getStringExtra("act").orEmpty()
        if (act.isEmpty()) return
        val ctx = context.applicationContext
        if (act == "volume_up" || act == "volume_down" || act == "mute") {
            // 华为在 shell 里改音量是静默失败的，只能让 App 自己调 AudioManager
            val am = ctx.getSystemService(Context.AUDIO_SERVICE) as android.media.AudioManager
            when (act) {
                "volume_up" -> am.adjustStreamVolume(
                    android.media.AudioManager.STREAM_MUSIC,
                    android.media.AudioManager.ADJUST_RAISE,
                    android.media.AudioManager.FLAG_SHOW_UI
                )
                "volume_down" -> am.adjustStreamVolume(
                    android.media.AudioManager.STREAM_MUSIC,
                    android.media.AudioManager.ADJUST_LOWER,
                    android.media.AudioManager.FLAG_SHOW_UI
                )
                else -> am.setStreamVolume(android.media.AudioManager.STREAM_MUSIC, 0, 0)
            }
            Log.i("MediaCmdRecever", "act=$act")
            return
        }
        val level = intent.getIntExtra("level", -1)
        val sec = if (level >= 0) level else intent.getIntExtra("sec", 10)
        val ratio = intent.getFloatExtra("ratio", 0f)
        val ok = MediaBridge.command(ctx, act, ratio, sec)
        Log.i("MediaCmdRecever", "act=$act sec=$sec ratio=$ratio ok=$ok")
    }
}
