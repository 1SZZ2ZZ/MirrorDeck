package com.yingchuang.cast

import android.app.Notification
import android.content.ComponentName
import android.content.Context
import android.media.MediaMetadata
import android.media.session.MediaController
import android.media.session.MediaSessionManager
import android.media.session.PlaybackState
import android.service.notification.NotificationListenerService
import android.util.Log
import org.json.JSONObject

/**
 * 把手机上“正在播放的视频”暴露给电脑端：读进度、暂停/继续、跳转。
 *
 * 用的是系统公开的 MediaSession 通道（需要用户授予「通知使用权」），
 * 不依赖无障碍点击，也不会因为某个 App 换了播放器内核就失效。
 */
object MediaBridge {

    private const val TAG = "MediaBridge"

    /** 通知监听服务是否已连上（等价于权限已授予）。 */
    @Volatile
    var connected = false

    private fun controllers(ctx: Context): List<MediaController> {
        return try {
            val msm = ctx.getSystemService(Context.MEDIA_SESSION_SERVICE) as MediaSessionManager
            val comp = ComponentName(ctx, MediaListenerService::class.java)
            msm.getActiveSessions(comp)
        } catch (e: SecurityException) {
            Log.w(TAG, "no notification access", e)
            emptyList()
        } catch (e: Exception) {
            Log.w(TAG, "sessions failed", e)
            emptyList()
        }
    }

    private fun pick(ctx: Context): MediaController? {
        val list = controllers(ctx)
        return list.firstOrNull { it.playbackState?.state == PlaybackState.STATE_PLAYING }
            ?: list.firstOrNull { (it.metadata?.getLong(MediaMetadata.METADATA_KEY_DURATION) ?: 0L) > 0 }
    }

    /** 返回 (是否在播, 位置 ms, 时长 ms)；读不到时长时 duration=0。 */
    fun snapshot(ctx: Context): Triple<Boolean, Long, Long> {
        val c = pick(ctx) ?: return Triple(false, 0L, 0L)
        val dur = c.metadata?.getLong(MediaMetadata.METADATA_KEY_DURATION) ?: 0L
        var pos = c.playbackState?.position ?: 0L
        if (pos < 0) pos = 0
        val playing = c.playbackState?.state == PlaybackState.STATE_PLAYING
        return Triple(playing, pos, dur)
    }

    /** act: play_pause / play / pause / seek(ratio) / skip(sec) */
    fun command(ctx: Context, act: String, ratio: Float, sec: Int): Boolean {
        val c = pick(ctx) ?: return false
        val tc = c.transportControls ?: return false
        val state = c.playbackState
        val playing = state?.state == PlaybackState.STATE_PLAYING
        val dur = c.metadata?.getLong(MediaMetadata.METADATA_KEY_DURATION) ?: 0L
        var pos = state?.position ?: 0L
        if (pos < 0) pos = 0
        return try {
            when (act) {
                "play_pause" -> if (playing) tc.pause() else tc.play()
                "play" -> tc.play()
                "pause" -> tc.pause()
                "next" -> tc.skipToNext()
                "prev" -> tc.skipToPrevious()
                "seek" -> {
                    val target = (dur * ratio.coerceIn(0f, 1f)).toLong()
                    if (dur > 0) tc.seekTo(target) else tc.seekTo(pos)
                }
                "skip" -> tc.seekTo((pos + sec * 1000L).coerceIn(0L, if (dur > 0) dur else Long.MAX_VALUE))
                else -> false
            }
            true
        } catch (e: Exception) {
            Log.w(TAG, "command $act failed", e)
            false
        }
    }
}

class MediaListenerService : NotificationListenerService() {

    override fun onCreate() {
        super.onCreate()
        NotificationBridge.bindService(this)
    }

    override fun onDestroy() {
        NotificationBridge.unbindService(this)
        super.onDestroy()
    }

    override fun onListenerConnected() {
        MediaBridge.connected = true
        // 刚连上时把「通知栏里已经有的」补一遍，电脑端一打开就有内容
        runCatching {
            val items = org.json.JSONArray()
            for (sbn in activeNotifications.orEmpty()) {
                describe(sbn)?.let { items.put(it) }
            }
            if (items.length() > 0) {
                NotificationBridge.push(JSONObject().apply {
                    put("t", "notif-list")
                    put("items", items)
                })
            }
        }
    }

    override fun onListenerDisconnected() {
        MediaBridge.connected = false
    }

    override fun onNotificationPosted(sbn: android.service.notification.StatusBarNotification?) {
        val obj = sbn?.let { describe(it) } ?: return
        NotificationBridge.push(obj)
    }

    override fun onNotificationRemoved(sbn: android.service.notification.StatusBarNotification?) {
        val key = sbn?.key ?: return
        NotificationBridge.push(JSONObject().apply {
            put("t", "notif-removed")
            put("key", key)
        })
    }

    /** 通知栏里的一条 → 电脑端能画的一行；不要的返回 null。 */
    private fun describe(sbn: android.service.notification.StatusBarNotification): JSONObject? {
        val pkg = sbn.packageName ?: return null
        if (pkg == packageName) return null
        // 系统自己的状态条（USB 已连接、电量低…）不是"来消息了"
        if (pkg == "android" || pkg == "com.android.systemui" || pkg == "com.android.settings") return null
        val n = sbn.notification ?: return null
        val flags = n.flags
        if (flags and Notification.FLAG_GROUP_SUMMARY != 0) return null
        // 充电、导航、正在投屏这类常驻通知不是"来消息了"，推过去只会刷屏
        if (flags and Notification.FLAG_ONGOING_EVENT != 0) return null
        val ex = n.extras ?: return null
        var title = ex.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty()
        if (title.isBlank()) title = ex.getCharSequence(Notification.EXTRA_TITLE_BIG)?.toString().orEmpty()
        var text = ex.getCharSequence(Notification.EXTRA_TEXT)?.toString().orEmpty()
        if (text.isBlank()) text = ex.getCharSequence(Notification.EXTRA_BIG_TEXT)?.toString().orEmpty()
        if (text.isBlank()) text = ex.getCharSequence(Notification.EXTRA_SUMMARY_TEXT)?.toString().orEmpty()
        if (title.isBlank() && text.isBlank()) return null
        if (title.isBlank()) {
            title = text
            text = ""
        }
        // 微信这类会把同一条聊天折叠成多条，标题正文一模一样的没必要重复推
        return JSONObject().apply {
            put("t", "notif")
            put("key", sbn.key)
            put("pkg", pkg)
            put("app", labelOf(pkg))
            put("title", title.trim().take(120))
            put("text", text.trim().take(220))
            put("ts", sbn.postTime)
        }
    }

    private fun labelOf(pkg: String): String = try {
        val pm = packageManager
        pm.getApplicationLabel(pm.getApplicationInfo(pkg, 0)).toString()
    } catch (e: Exception) {
        pkg.substringAfterLast('.').replaceFirstChar { it.uppercase() }
    }
}

/**
 * 通知转发：手机上的消息通知经伴侣通道推到电脑首页。
 * 没连电脑时先攒着，连上后补发最近几条，别让首屏空着。
 */
object NotificationBridge {

    private const val MAX_PENDING = 12

    @Volatile
    private var sink: ((JSONObject) -> Unit)? = null

    @Volatile
    private var service: NotificationListenerService? = null

    private val pending = java.util.ArrayDeque<JSONObject>()

    fun bindService(s: NotificationListenerService) {
        service = s
    }

    fun unbindService(s: NotificationListenerService) {
        if (service === s) service = null
    }

    fun attach(fn: (JSONObject) -> Unit) {
        sink = fn
        val backlog = synchronized(pending) {
            val copy = pending.toList()
            pending.clear()
            copy
        }
        backlog.forEach { runCatching { fn(it) } }
    }

    fun detach() {
        sink = null
    }

    fun push(obj: JSONObject) {
        val fn = sink
        if (fn != null) {
            runCatching { fn(obj) }
            return
        }
        synchronized(pending) {
            if (pending.size >= MAX_PENDING) pending.removeFirst()
            pending.addLast(obj)
        }
    }

    fun dismiss(key: String) {
        runCatching { service?.cancelNotification(key) }
    }

    fun dismissAll() {
        runCatching { service?.cancelAllNotifications() }
    }
}
